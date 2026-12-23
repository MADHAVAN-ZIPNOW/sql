// AI SQL Assistant on Azure Container Apps. NOT deployed or tested by the author (no Azure subscription was available):
// compile with `az bicep build`, review with `az deployment group what-if`, and read docs/06-deployment.md before the first deploy.
targetScope = 'resourceGroup'

@description('Short lowercase name used to derive resource names (3-12 chars).')
@minLength(3)
@maxLength(12)
param name string = 'sqlassist'
param location string = resourceGroup().location

@description('Public URL users will open, e.g. https://sql.contoso.com (CORS + email links). Leave the default to use the generated *.azurecontainerapps.io address.')
param publicUrl string = ''

@secure()
@description('32+ random characters. Stored in Key Vault, never in app settings.')
param jwtSecret string
@secure()
@description('urlsafe base64 of 32 random bytes (the key-encryption key for customer database passwords).')
param encryptionKey string
@secure()
param dbAdminPassword string
@description('SMTP relay used for verification, password-reset and invitation emails (e.g. Azure Communication Services SMTP). Required: production refuses to start without it.')
param smtpHost string
param smtpPort int = 587
param smtpUser string = ''
@secure()
param smtpPassword string = ''
param emailFrom string

@secure()
@description('Optional. Without it the AI endpoints answer 503.')
param anthropicApiKey string = ''

@description('Two-pass deploy. Pass 1 (false): registry, database, Key Vault, environment. Then push images. Pass 2 (true): apps and migration job.')
param deployApps bool = false

@description('Image tags, set by the deploy workflow. Use a real tag/digest, not latest.')
param backendTag string = 'initial'
param webTag string = 'initial'

@description('Proxies that append to X-Forwarded-For in front of the API: ingress -> nginx -> internal ingress = 3. Verify after the first deploy (see docs/06-deployment.md).')
param trustedProxyHops int = 3

var suffix = uniqueString(resourceGroup().id, name)
var acrName = '${name}${suffix}'
var kvName = take('${name}-kv-${suffix}', 24)
var pgName = '${name}-pg-${suffix}'
var dbName = 'sqlassist'

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${name}-logs'
  location: location
  properties: { sku: { name: 'PerGB2018' }, retentionInDays: 90 }
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${name}-id'
  location: location
}

resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: acrName
  location: location
  sku: { name: 'Basic' }
  properties: { adminUserEnabled: false }
}

var acrPullRole = '7f951dda-4ed3-4680-a7ca-43fe172d538d'
resource acrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: acr
  name: guid(acr.id, identity.id, acrPullRole)
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', acrPullRole)
  }
}

resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: kvName
  location: location
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    enablePurgeProtection: true
    softDeleteRetentionInDays: 30
  }
}

var kvSecretsUserRole = '4633458b-17de-408a-b874-0445c86b69e6'
resource kvRead 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: kv
  name: guid(kv.id, identity.id, kvSecretsUserRole)
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', kvSecretsUserRole)
  }
}

resource sJwt 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = { parent: kv, name: 'jwt-secret', properties: { value: jwtSecret } }
resource sEnc 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = { parent: kv, name: 'encryption-key', properties: { value: encryptionKey } }
resource sDbUrl 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'database-url'
  properties: { value: 'postgresql+asyncpg://sqlassistadmin:${uriComponent(dbAdminPassword)}@${pg.properties.fullyQualifiedDomainName}:5432/${dbName}?ssl=require' }
}
resource sSmtp 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = if (!empty(smtpPassword)) { parent: kv, name: 'smtp-password', properties: { value: smtpPassword } }
resource sAi 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = if (!empty(anthropicApiKey)) { parent: kv, name: 'anthropic-api-key', properties: { value: anthropicApiKey } }

resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2023-12-01-preview' = {
  name: pgName
  location: location
  sku: { name: 'Standard_B1ms', tier: 'Burstable' }
  properties: {
    version: '16'
    administratorLogin: 'sqlassistadmin'
    administratorLoginPassword: dbAdminPassword
    storage: { storageSizeGB: 32 }
    backup: { backupRetentionDays: 14, geoRedundantBackup: 'Disabled' }
    highAvailability: { mode: 'Disabled' }
    authConfig: { passwordAuth: 'Enabled', activeDirectoryAuth: 'Disabled' }
  }
}
resource pgDb 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2023-12-01-preview' = { parent: pg, name: dbName }
// Reachable from Azure services only (0.0.0.0 rule). Move the server into a VNet with a private endpoint for stricter isolation.
resource pgFw 'Microsoft.DBforPostgreSQL/flexibleServers/firewallRules@2023-12-01-preview' = {
  parent: pg
  name: 'AllowAzureServices'
  properties: { startIpAddress: '0.0.0.0', endIpAddress: '0.0.0.0' }
}

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: '${name}-env'
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: { customerId: logs.properties.customerId, sharedKey: logs.listKeys().primarySharedKey }
    }
  }
}

var registry = [{ server: acr.properties.loginServer, identity: identity.id }]
var kvRef = '${kv.properties.vaultUri}secrets/'
var secrets = concat([
  { name: 'jwt-secret', keyVaultUrl: '${kvRef}jwt-secret', identity: identity.id }
  { name: 'encryption-key', keyVaultUrl: '${kvRef}encryption-key', identity: identity.id }
  { name: 'database-url', keyVaultUrl: '${kvRef}database-url', identity: identity.id }
], empty(smtpPassword) ? [] : [{ name: 'smtp-password', keyVaultUrl: '${kvRef}smtp-password', identity: identity.id }],
   empty(anthropicApiKey) ? [] : [{ name: 'anthropic-api-key', keyVaultUrl: '${kvRef}anthropic-api-key', identity: identity.id }])

var webFqdnGuess = 'https://${name}-web.${env.properties.defaultDomain}'
var origin = empty(publicUrl) ? webFqdnGuess : publicUrl

var backendEnv = concat([
  { name: 'APP_ENV', value: 'production' }
  { name: 'DATABASE_URL', secretRef: 'database-url' }
  { name: 'JWT_SECRET', secretRef: 'jwt-secret' }
  { name: 'ENCRYPTION_KEY', secretRef: 'encryption-key' }
  { name: 'CORS_ORIGINS', value: origin }
  { name: 'FRONTEND_URL', value: origin }
  { name: 'COOKIE_SECURE', value: 'true' }
  { name: 'ALLOW_PRIVATE_DB_HOSTS', value: 'false' }
  { name: 'BILLING_ALLOW_UNPAID_UPGRADES', value: 'false' }
  { name: 'TRUSTED_PROXY_HOPS', value: string(trustedProxyHops) }
  { name: 'EMAIL_BACKEND', value: 'smtp' }
  { name: 'SMTP_HOST', value: smtpHost }
  { name: 'SMTP_PORT', value: string(smtpPort) }
  { name: 'SMTP_USER', value: smtpUser }
  { name: 'EMAIL_FROM', value: emailFrom }
], empty(smtpPassword) ? [] : [{ name: 'SMTP_PASSWORD', secretRef: 'smtp-password' }], empty(anthropicApiKey) ? [] : [{ name: 'ANTHROPIC_API_KEY', secretRef: 'anthropic-api-key' }])

resource backend 'Microsoft.App/containerApps@2024-03-01' = if (deployApps) {
  name: '${name}-backend'
  location: location
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identity.id}': {} } }
  dependsOn: [acrPull, kvRead]
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      activeRevisionsMode: 'Single'
      registries: registry
      secrets: secrets
      // internal: only the web app can reach the API
      ingress: { external: false, targetPort: 8000, transport: 'auto', allowInsecure: false }
    }
    template: {
      containers: [{
        name: 'api'
        image: '${acr.properties.loginServer}/sqlassist-backend:${backendTag}'
        resources: { cpu: json('0.5'), memory: '1Gi' }
        env: backendEnv
        probes: [
          { type: 'Startup', httpGet: { path: '/api/v1/health/live', port: 8000 }, initialDelaySeconds: 5, periodSeconds: 5, failureThreshold: 30 }
          { type: 'Liveness', httpGet: { path: '/api/v1/health/live', port: 8000 }, periodSeconds: 20 }
          { type: 'Readiness', httpGet: { path: '/api/v1/health/ready', port: 8000 }, periodSeconds: 10 }
        ]
      }]
      // ONE replica: rate limits and login lockout counters live in process memory. Raise this only after moving them to Redis.
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}

resource web 'Microsoft.App/containerApps@2024-03-01' = if (deployApps) {
  name: '${name}-web'
  location: location
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identity.id}': {} } }
  dependsOn: [acrPull]
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      activeRevisionsMode: 'Single'
      registries: registry
      ingress: { external: true, targetPort: 8080, transport: 'auto', allowInsecure: false }
    }
    template: {
      containers: [{
        name: 'web'
        image: '${acr.properties.loginServer}/sqlassist-web:${webTag}'
        resources: { cpu: json('0.25'), memory: '0.5Gi' }
        env: [{ name: 'BACKEND_URL', value: 'https://${backend!.properties.configuration.ingress.fqdn}' }]
        probes: [
          { type: 'Liveness', httpGet: { path: '/healthz', port: 8080 }, periodSeconds: 20 }
          { type: 'Readiness', httpGet: { path: '/healthz', port: 8080 }, periodSeconds: 10 }
        ]
      }]
      scale: { minReplicas: 1, maxReplicas: 3 }
    }
  }
}

// `alembic upgrade head`, started by the deploy workflow BEFORE the new revision rolls out.
resource migrate 'Microsoft.App/jobs@2024-03-01' = if (deployApps) {
  name: '${name}-migrate'
  location: location
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identity.id}': {} } }
  dependsOn: [acrPull, kvRead]
  properties: {
    environmentId: env.id
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 600
      replicaRetryLimit: 0
      registries: registry
      secrets: secrets
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
    }
    template: {
      containers: [{
        name: 'migrate'
        image: '${acr.properties.loginServer}/sqlassist-backend:${backendTag}'
        command: ['alembic', 'upgrade', 'head']
        resources: { cpu: json('0.25'), memory: '0.5Gi' }
        env: backendEnv
      }]
    }
  }
}

output webUrl string = deployApps ? 'https://${web!.properties.configuration.ingress.fqdn}' : 'apps not deployed yet'
output acrName string = acr.name
output keyVault string = kv.name

import uuid

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import AuthContext, get_auth_context, get_org_service, require_org_permission
from app.core.rate_limit import limit
from app.schemas.auth import MessageResponse
from app.schemas.tenancy import (InvitationOut, InviteAccept, InviteCreate, MemberOut, OrganizationCreate, OrganizationOut,
                                 OrganizationUpdate, RoleChange, WorkspaceIn, WorkspaceOut)
from app.services.organization import OrganizationService

router = APIRouter(tags=["organizations"])
Svc = Depends(get_org_service)


@router.post("/organizations", response_model=OrganizationOut, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(limit("org_create", 10, 3600))])
async def create_org(body: OrganizationCreate, ctx: AuthContext = Depends(get_auth_context), svc: OrganizationService = Svc):
    return await svc.create(ctx.user, body.name)


@router.get("/organizations/{org_id}", response_model=OrganizationOut)
async def get_org(org_id: uuid.UUID, _: AuthContext = Depends(require_org_permission("org:read")), svc: OrganizationService = Svc):
    return await svc.get(org_id)


@router.patch("/organizations/{org_id}", response_model=OrganizationOut)
async def update_org(org_id: uuid.UUID, body: OrganizationUpdate, ctx: AuthContext = Depends(require_org_permission("org:update")),
                     svc: OrganizationService = Svc):
    return await svc.update(org_id, ctx.user, body.name)


@router.get("/organizations/{org_id}/members", response_model=list[MemberOut])
async def list_members(org_id: uuid.UUID, _: AuthContext = Depends(require_org_permission("member:read")), svc: OrganizationService = Svc):
    return await svc.list_members(org_id)


@router.patch("/organizations/{org_id}/members/{user_id}", response_model=MemberOut)
async def change_role(org_id: uuid.UUID, user_id: uuid.UUID, body: RoleChange,
                      ctx: AuthContext = Depends(require_org_permission("member:manage")), svc: OrganizationService = Svc):
    return await svc.change_role(org_id, ctx.user, user_id, body.role)


@router.delete("/organizations/{org_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(org_id: uuid.UUID, user_id: uuid.UUID,
                        ctx: AuthContext = Depends(require_org_permission("member:manage")), svc: OrganizationService = Svc):
    await svc.remove(org_id, ctx.user, user_id)
    return Response(status_code=204)


@router.post("/organizations/{org_id}/invitations", response_model=InvitationOut, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(limit("invite", 30, 3600))])
async def invite(org_id: uuid.UUID, body: InviteCreate, ctx: AuthContext = Depends(require_org_permission("member:invite")),
                 svc: OrganizationService = Svc):
    return await svc.invite(org_id, ctx.user, str(body.email), body.role)


@router.get("/organizations/{org_id}/invitations", response_model=list[InvitationOut])
async def list_invitations(org_id: uuid.UUID, _: AuthContext = Depends(require_org_permission("member:invite")),
                           svc: OrganizationService = Svc):
    return await svc.list_invitations(org_id)


@router.delete("/organizations/{org_id}/invitations/{inv_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_invitation(org_id: uuid.UUID, inv_id: uuid.UUID,
                            ctx: AuthContext = Depends(require_org_permission("member:invite")), svc: OrganizationService = Svc):
    await svc.revoke_invitation(org_id, ctx.user, inv_id)
    return Response(status_code=204)


@router.post("/invitations/accept", response_model=OrganizationOut, dependencies=[Depends(limit("accept", 20, 3600))])
async def accept_invitation(body: InviteAccept, ctx: AuthContext = Depends(get_auth_context), svc: OrganizationService = Svc):
    return await svc.accept(ctx.user, body.token)


@router.get("/organizations/{org_id}/workspaces", response_model=list[WorkspaceOut])
async def list_workspaces(org_id: uuid.UUID, _: AuthContext = Depends(require_org_permission("org:read")), svc: OrganizationService = Svc):
    return await svc.workspaces.list(org_id)


@router.post("/organizations/{org_id}/workspaces", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
async def create_workspace(org_id: uuid.UUID, body: WorkspaceIn, ctx: AuthContext = Depends(require_org_permission("org:update")),
                           svc: OrganizationService = Svc):
    return await svc.create_workspace(org_id, ctx.user, body.name, body.description)


@router.put("/organizations/{org_id}/workspaces/{ws_id}", response_model=WorkspaceOut)
async def update_workspace(org_id: uuid.UUID, ws_id: uuid.UUID, body: WorkspaceIn,
                           ctx: AuthContext = Depends(require_org_permission("org:update")), svc: OrganizationService = Svc):
    return await svc.update_workspace(org_id, ctx.user, ws_id, body.name, body.description)


@router.delete("/organizations/{org_id}/workspaces/{ws_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workspace(org_id: uuid.UUID, ws_id: uuid.UUID, ctx: AuthContext = Depends(require_org_permission("org:update")),
                           svc: OrganizationService = Svc):
    await svc.delete_workspace(org_id, ctx.user, ws_id)
    return Response(status_code=204)

"""Root and /system endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..auth import require_principal

from ..links import api_url

PRODUCT_TITLE = "PI Web API 2023 SP1 (Simulator)"
PRODUCT_VERSION = "1.19.0.0"

router = APIRouter(prefix="/piwebapi", tags=["System"], dependencies=[Depends(require_principal)])


@router.get("")
@router.get("/", include_in_schema=False)
def root(request: Request):
    return {
        "Links": {
            "Self": api_url(request),
            "AssetServers": api_url(request, "assetservers"),
            "DataServers": api_url(request, "dataservers"),
            "System": api_url(request, "system"),
        }
    }


@router.get("/system")
def system(request: Request):
    return {
        "Links": {
            "Self": api_url(request, "system"),
            "Versions": api_url(request, "system", "versions"),
            "UserInfo": api_url(request, "system", "userinfo"),
        },
        "ProductTitle": PRODUCT_TITLE,
        "ProductVersion": PRODUCT_VERSION,
    }


@router.get("/system/versions")
def versions():
    return {"PI Web API": {"FullVersion": PRODUCT_VERSION, "MajorMinorRevision": "1.19.0", "Build": "0"}}


@router.get("/system/userinfo")
def userinfo(request: Request):
    p = request.state.principal
    return {
        "IdentityType": "WindowsIdentity" if p.scheme == "negotiate" else "GenericIdentity",
        "Name": p.name,
        "IsAuthenticated": p.scheme != "anonymous",
        "SID": "S-1-5-21-0-0-0-1001",
        "ImpersonationLevel": "Impersonation",
    }

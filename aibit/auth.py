"""Sign-in for the hosted version.

The page signs the reader in with Firebase Authentication and sends the ID
token with every request. `firebase_user` checks that token and returns the
reader's Firebase user id, which becomes the key for all their progress.
"""
from fastapi import Header, HTTPException


def make_firebase_user(storage, project: str):
    """Build the FastAPI dependency. Imported lazily so the local version needs no Firebase packages."""
    import firebase_admin
    from firebase_admin import auth

    if not firebase_admin._apps:
        firebase_admin.initialize_app(options={"projectId": project})

    def firebase_user(authorization: str = Header(default="")) -> str:
        if not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="sign in first")
        try:
            claims = auth.verify_id_token(authorization.removeprefix("Bearer "))
        except Exception as exc:
            raise HTTPException(status_code=401, detail="sign-in expired, please sign in again") from exc
        # First visit: create the reader with the name on their account.
        name = claims.get("name") or (claims.get("email") or "Reader").split("@")[0]
        reader = storage.user(claims["uid"], name=name[:40])
        if claims.get("email") and reader.get("email") != claims["email"]:
            storage.update_user(claims["uid"], email=claims["email"])     # used for the morning email
        return claims["uid"]

    return firebase_user

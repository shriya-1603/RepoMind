"""Sign up, log in and user profile endpoints."""
import base64
import json
import binascii
import re
import secrets
import sqlite3
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    login_limiter,
    password_problem,
    verify_password,
)
from app.services import user_store

router = APIRouter()

USERNAME_RE = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$')
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
RESERVED_USERNAMES = {'admin', 'api', 'auth', 'login', 'logout', 'signup', 'settings', 'profile', 'me', 'users'}

AVATAR_TYPES = {
    'image/png': ('png', [b'\x89PNG\r\n\x1a\n']),
    'image/jpeg': ('jpg', [b'\xff\xd8\xff']),
    'image/gif': ('gif', [b'GIF87a', b'GIF89a']),
    'image/webp': ('webp', [b'RIFF']),
}
MAX_AVATAR_BYTES = 2 * 1024 * 1024


# ── Schemas ─────────────────────────────────────────────────────────────────

class SignupRequest(BaseModel):
    username: str = Field(..., max_length=39)
    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=200)
    name: str = Field('', max_length=80)


class LoginRequest(BaseModel):
    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=200)


class ProfileUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=80)
    bio: Optional[str] = Field(None, max_length=280)
    location: Optional[str] = Field(None, max_length=80)
    website: Optional[str] = Field(None, max_length=200)


class ActiveRepo(BaseModel):
    analysis_id: Optional[str] = Field(None, max_length=100)
    repo_url: Optional[str] = Field(None, max_length=2000)
    repo_name: Optional[str] = Field(None, max_length=300)
    source: str = Field('none', pattern='^(neo4j|mock|none)$')


class TutorialState(BaseModel):
    completed: bool


class AvatarUpload(BaseModel):
    data_url: str = Field(..., max_length=3 * 1024 * 1024)


# ── Helpers ─────────────────────────────────────────────────────────────────

def _avatar_url(user: Dict[str, Any]) -> Optional[str]:
    if not user.get('avatar_file'):
        return None
    return f"/users/{user['username']}/avatar?v={user['avatar_file'].rsplit('.', 1)[0][-8:]}"


def public_user(user: Dict[str, Any], include_private: bool = False) -> Dict[str, Any]:
    out = {
        'id': user['id'],
        'username': user['username'],
        'name': user['name'],
        'bio': user['bio'],
        'location': user['location'],
        'website': user['website'],
        'avatar_url': _avatar_url(user),
        'created_at': user['created_at'],
    }
    if include_private:
        out['email'] = user['email']
        out['tutorial_completed'] = bool(user.get('tutorial_completed'))
        try:
            out['active_repo'] = json.loads(user['active_repo']) if user.get('active_repo') else None
        except ValueError:
            out['active_repo'] = None
    return out


def _token_from_header(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(' ')
    if scheme.lower() != 'bearer' or not token:
        return None
    return token.strip()


def get_optional_user(authorization: Optional[str] = Header(None)) -> Optional[Dict[str, Any]]:
    token = _token_from_header(authorization)
    if not token:
        return None
    user_id = decode_access_token(token)
    if user_id is None:
        return None
    return user_store.get_user_by_id(user_id)


def get_current_user(authorization: Optional[str] = Header(None)) -> Dict[str, Any]:
    user = get_optional_user(authorization)
    if user is None:
        raise HTTPException(status_code=401, detail='Not signed in.', headers={'WWW-Authenticate': 'Bearer'})
    return user


def _auth_response(user: Dict[str, Any]) -> Dict[str, Any]:
    return {'token': create_access_token(user['id']), 'user': public_user(user, include_private=True)}


def _clean_website(value: str) -> str:
    value = value.strip()
    if not value:
        return ''
    if not re.match(r'^https?://', value, re.I):
        value = 'https://' + value
    if not re.match(r'^https?://[^\s<>"]+$', value, re.I):
        raise HTTPException(status_code=400, detail='Website must be a valid URL.')
    return value


# ── Auth ────────────────────────────────────────────────────────────────────

@router.post('/auth/signup')
def signup(payload: SignupRequest) -> Dict[str, Any]:
    username = payload.username.strip()
    email = payload.email.strip().lower()

    if not USERNAME_RE.match(username):
        raise HTTPException(
            status_code=400,
            detail='Username may only contain letters, numbers and single hyphens, and cannot start or end with a hyphen.',
        )
    if '--' in username or username.lower() in RESERVED_USERNAMES:
        raise HTTPException(status_code=400, detail='That username is not available.')
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail='Enter a valid email address.')
    problem = password_problem(payload.password)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    if user_store.username_taken(username):
        raise HTTPException(status_code=409, detail='That username is already taken.')
    if user_store.email_taken(email):
        raise HTTPException(status_code=409, detail='An account with that email already exists.')

    try:
        user = user_store.create_user(username, email, hash_password(payload.password), payload.name.strip())
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail='That username or email is already registered.')
    return _auth_response(user)


@router.post('/auth/login')
def login(payload: LoginRequest, request: Request) -> Dict[str, Any]:
    email = payload.email.strip().lower()
    client_ip = request.client.host if request.client else 'unknown'
    limiter_key = f'{client_ip}|{email}'
    if login_limiter.is_blocked(limiter_key):
        raise HTTPException(status_code=429, detail='Too many failed attempts. Try again in a few minutes.')

    user = user_store.get_user_by_email(email)
    if not verify_password(payload.password, user['password_hash'] if user else None) or user is None:
        login_limiter.record_failure(limiter_key)
        raise HTTPException(status_code=401, detail='Incorrect email or password.')

    login_limiter.reset(limiter_key)
    return _auth_response(user)


@router.get('/auth/me')
def me(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return public_user(user, include_private=True)


# ── Profile ─────────────────────────────────────────────────────────────────

@router.patch('/users/me')
def update_me(payload: ProfileUpdate, user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    fields: Dict[str, str] = {}
    for key in ('name', 'bio', 'location'):
        value = getattr(payload, key)
        if value is not None:
            fields[key] = value.strip()
    if payload.website is not None:
        fields['website'] = _clean_website(payload.website)
    updated = user_store.update_profile(user['id'], fields)
    if fields:
        user_store.add_activity(user['id'], 'profile', 'Updated their profile')
    return public_user(updated, include_private=True)


@router.put('/users/me/active-repo')
def set_active_repo(payload: ActiveRepo, user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """Remember which repository this account is exploring, so it follows them across devices."""
    value = json.dumps(payload.model_dump()) if payload.analysis_id else None
    return public_user(user_store.set_active_repo(user['id'], value), include_private=True)


@router.put('/users/me/tutorial')
def set_tutorial(payload: TutorialState, user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return public_user(user_store.set_tutorial_completed(user['id'], payload.completed), include_private=True)


@router.put('/users/me/avatar')
def upload_avatar(payload: AvatarUpload, user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    m = re.match(r'^data:(image/[a-z]+);base64,(.+)$', payload.data_url, re.S)
    if not m or m.group(1) not in AVATAR_TYPES:
        raise HTTPException(status_code=400, detail='Avatar must be a PNG, JPEG, GIF or WebP image.')
    ext, magics = AVATAR_TYPES[m.group(1)]
    try:
        data = base64.b64decode(m.group(2), validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail='Avatar image could not be read.')
    if len(data) > MAX_AVATAR_BYTES:
        raise HTTPException(status_code=413, detail='Avatar must be 2 MB or smaller.')
    if not any(data.startswith(sig) for sig in magics) or (ext == 'webp' and data[8:12] != b'WEBP'):
        raise HTTPException(status_code=400, detail='File contents do not match the image type.')

    filename = f"{user['id']}_{secrets.token_hex(8)}.{ext}"
    (user_store.AVATAR_DIR / filename).write_bytes(data)
    old = user.get('avatar_file')
    updated = user_store.set_avatar(user['id'], filename)
    if old:
        (user_store.AVATAR_DIR / old).unlink(missing_ok=True)
    return public_user(updated, include_private=True)


@router.delete('/users/me/avatar')
def delete_avatar(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    old = user.get('avatar_file')
    updated = user_store.set_avatar(user['id'], None)
    if old:
        (user_store.AVATAR_DIR / old).unlink(missing_ok=True)
    return public_user(updated, include_private=True)


@router.get('/users/{username}/avatar')
def get_avatar(username: str) -> FileResponse:
    user = user_store.get_user_by_username(username)
    if not user or not user.get('avatar_file'):
        raise HTTPException(status_code=404, detail='No avatar.')
    path = user_store.AVATAR_DIR / user['avatar_file']
    if not path.is_file():
        raise HTTPException(status_code=404, detail='No avatar.')
    ext = path.suffix.lstrip('.')
    media = {'png': 'image/png', 'jpg': 'image/jpeg', 'gif': 'image/gif', 'webp': 'image/webp'}[ext]
    return FileResponse(
        path,
        media_type=media,
        headers={'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'public, max-age=86400'},
    )


@router.get('/users/{username}')
def get_profile(username: str, viewer: Optional[Dict[str, Any]] = Depends(get_optional_user)) -> Dict[str, Any]:
    user = user_store.get_user_by_username(username)
    if not user:
        raise HTTPException(status_code=404, detail='User not found.')
    is_self = viewer is not None and viewer['id'] == user['id']
    repos: List[Dict[str, Any]] = user_store.list_repos(user['id'])
    return {
        'user': public_user(user, include_private=is_self),
        'is_self': is_self,
        'repositories': repos,
        'activity': user_store.list_activity(user['id']),
        'calendar': user_store.activity_calendar(user['id']),
        'stats': {
            'repositories': len(repos),
            'analyses': sum(r.get('analysis_count') or 0 for r in repos),
        },
    }

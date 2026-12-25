from fastapi import APIRouter, HTTPException, Depends, status
from pydantic import BaseModel, EmailStr, Field

from database import get_connection
from auth import (
    hash_password,
    verify_password,
    create_access_token,
    get_current_user,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


class SignupRequest(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


@router.post("/signup", status_code=status.HTTP_201_CREATED)
def signup(data: SignupRequest):
    name = data.name.strip()
    email = str(data.email).strip().lower()

    if len(name) < 2:
        raise HTTPException(status_code=400, detail="Enter a valid name.")

    connection = get_connection()

    try:
        cursor = connection.cursor()

        cursor.execute(
            "SELECT id FROM users WHERE LOWER(email) = %s",
            (email,),
        )

        if cursor.fetchone():
            raise HTTPException(
                status_code=409,
                detail="An account with this email already exists.",
            )

        password_hash_value = hash_password(data.password)

        cursor.execute(
            """
            INSERT INTO users (name, email, password_hash, role)
            VALUES (%s, %s, %s, 'analyst')
            RETURNING id, name, email, role
            """,
            (name, email, password_hash_value),
        )

        user = cursor.fetchone()
        connection.commit()

        return {
            "message": "Account created successfully.",
            "user": {
                "id": user[0],
                "name": user[1],
                "email": user[2],
                "role": user[3],
            },
        }

    except HTTPException:
        connection.rollback()
        raise
    except Exception:
        connection.rollback()
        raise HTTPException(
            status_code=500,
            detail="Could not create the account.",
        )
    finally:
        connection.close()


@router.post("/login")
def login(data: LoginRequest):
    email = str(data.email).strip().lower()

    connection = get_connection()

    try:
        cursor = connection.cursor()

        cursor.execute(
            """
            SELECT id, name, email, password_hash, role, is_active
            FROM users
            WHERE LOWER(email) = %s
            """,
            (email,),
        )

        user = cursor.fetchone()
        cursor.close()

    finally:
        connection.close()

    if (
        not user
        or not user[5]
        or not verify_password(data.password, user[3])
    ):
        raise HTTPException(
            status_code=401,
            detail="Incorrect email or password.",
        )

    token = create_access_token(user[0])

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user[0],
            "name": user[1],
            "email": user[2],
            "role": user[4],
        },
    }


@router.get("/me")
def get_my_profile(current_user=Depends(get_current_user)):
    return {"user": current_user}
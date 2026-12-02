import base64
import csv
import hashlib
import hmac
import io
import json
import time
from pathlib import PurePosixPath, PureWindowsPath
from uuid import uuid4
 
from fastapi import Depends, FastAPI, HTTPException, UploadFile
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from Azure.blob_storage import get_blob_container
 
USERNAME = "admin"
PASSWORD = "admin123"
JWT_SECRET = b"day-2-demo-secret"
 
app = FastAPI()
bearer = HTTPBearer()
 
 
class Login(BaseModel):
    username: str
    password: str
 
 
def encode_part(value):
    if isinstance(value, dict):
        json_text = json.dumps(value)
        value = json_text.encode()
 
    encoded_value = base64.urlsafe_b64encode(value)
 
    return encoded_value.rstrip(b"=").decode()
 
 
def create_signature(message):
    signature = hmac.new(
        JWT_SECRET,
        message.encode(),
        hashlib.sha256,
    ).digest()
 
    return encode_part(signature)
 
 
def decode_payload(payload):
    padding = "=" * (-len(payload) % 4)
    decoded_bytes = base64.urlsafe_b64decode(payload + padding)
 
    return json.loads(decoded_bytes)
 
 
def create_jwt(username):
    header = encode_part({"alg": "HS256", "typ": "JWT"})
    payload = encode_part({"sub": username, "exp": int(time.time()) + 3600})
    message = f"{header}.{payload}"
    signature = create_signature(message)
 
    return f"{message}.{signature}"
 
 
def read_jwt(token):
    try:
        header, payload, signature = token.split(".")
        message = f"{header}.{payload}"
        correct_signature = create_signature(message)
 
        if not hmac.compare_digest(signature, correct_signature):
            return None
 
        user_data = decode_payload(payload)
 
        if user_data["exp"] < time.time():
            return None
 
        return user_data
 
    except Exception:
        return None
 
 
@app.post("/token")
def create_token(login: Login):
    if login.username != USERNAME or login.password != PASSWORD:
        raise HTTPException(status_code=401, detail="Invalid username or password")
 
    return {"access_token": create_jwt(login.username), "token_type": "bearer"}
 
 
@app.get("/protected")
def protected(credentials: HTTPAuthorizationCredentials = Depends(bearer)):
    user = read_jwt(credentials.credentials)
 
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
 
    return {"message": f"Hello, {user['sub']}"}


@app.post("/upload", summary="Upload a CSV file to the bronze layer")
async def upload_csv(
    file: UploadFile,
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
):
    if read_jwt(credentials.credentials) is None:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    filename = file.filename or ""
    safe_filename = PurePosixPath(
        PureWindowsPath(filename.replace("/", "\\")).name
    ).name
    if not safe_filename or not safe_filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Upload a .csv file")

    content = await file.read(50 * 1024 * 1024 + 1)
    if len(content) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="CSV file exceeds 50 MiB")
    try:
        first_row = next(csv.reader(io.StringIO(content.decode("utf-8-sig"))), None)
    except (UnicodeDecodeError, csv.Error):
        raise HTTPException(
            status_code=400, detail="CSV must be valid UTF-8 text"
        ) from None
    if not first_row or not any(cell.strip() for cell in first_row):
        raise HTTPException(status_code=400, detail="CSV must include a header row")

    blob_name = f"bronze/{uuid4().hex}_{safe_filename}"
    try:
        container = get_blob_container()
        container.get_blob_client(blob_name).upload_blob(
            content, overwrite=False, content_type="text/csv; charset=utf-8"
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Could not save CSV to Blob Storage: {exc}",
        ) from exc
    finally:
        await file.close()

    return {
        "message": "CSV uploaded",
        "container": container.container_name,
        "bronze_blob": blob_name,
    }
 

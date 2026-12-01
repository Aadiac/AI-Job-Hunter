from pathlib import Path
import base64, mimetypes
from email.message import EmailMessage

BASE = Path(__file__).resolve().parents[1]
CLIENT_FILE = BASE / "credentials.json"
TOKEN_FILE = BASE / "token.json"

SCOPES = ["https://www.googleapis.com/auth/gmail.compose", "https://www.googleapis.com/auth/gmail.send"]

def connect_gmail():
    from google_auth_oauthlib.flow import InstalledAppFlow
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_FILE), SCOPES)
    creds = flow.run_local_server(port=0)
    TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    return True

def gmail_service():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    if not TOKEN_FILE.exists():
        raise RuntimeError("Gmail is not connected. Add credentials.json and connect Gmail first.")
    import json
    info = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    creds = Credentials.from_authorized_user_info(info, SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    return build("gmail", "v1", credentials=creds)

def create_draft(to, subject, body, attachment_path, attachment_name=None):
    if not to:
        raise ValueError("No application email was found. Add/verify the recipient manually.")
    message = EmailMessage()
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    path = Path(attachment_path)
    filename = attachment_name or path.name
    mime, _ = mimetypes.guess_type(filename)
    maintype, subtype = (mime or "application/octet-stream").split("/", 1)
    message.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype, filename=filename)
    encoded = base64.urlsafe_b64encode(message.as_bytes()).decode()
    result = gmail_service().users().drafts().create(userId="me", body={"message": {"raw": encoded}}).execute()
    return result["id"]


def send_email(to, subject, body, attachment_path, attachment_name=None):
    if not to:
        raise ValueError("No application email was found. Add/verify the recipient manually.")
    message = EmailMessage()
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    path = Path(attachment_path)
    filename = attachment_name or path.name
    mime, _ = mimetypes.guess_type(filename)
    maintype, subtype = (mime or "application/octet-stream").split("/", 1)
    message.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype, filename=filename)
    encoded = base64.urlsafe_b64encode(message.as_bytes()).decode()
    result = gmail_service().users().messages().send(userId="me", body={"raw": encoded}).execute()
    return result["id"]

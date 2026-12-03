"""Create a user from the command line (use it for the first admin).

    python -m scripts.create_user admin@yourcompany.com "Your Name" ADMIN
"""
import getpass
import sys

from sqlmodel import Session, select

from aisales.auth import hash_password
from aisales.db import engine, init_db
from aisales.models import User

if len(sys.argv) < 3:
    sys.exit(__doc__)
email, name = sys.argv[1].lower(), sys.argv[2]
role = sys.argv[3] if len(sys.argv) > 3 else "SALES"
team = sys.argv[4] if len(sys.argv) > 4 else None
if role not in ("SALES", "MANAGER", "ADMIN"):
    sys.exit("role must be SALES, MANAGER or ADMIN")
pw = getpass.getpass("Password (8+ characters): ")
if len(pw) < 8:
    sys.exit("Password too short")
init_db()
with Session(engine) as s:
    if s.exec(select(User).where(User.email == email)).first():
        sys.exit("A user with this email already exists")
    s.add(User(email=email, name=name, role=role, team=team, password_hash=hash_password(pw)))
    s.commit()
print(f"Created {role} {name} <{email}>")

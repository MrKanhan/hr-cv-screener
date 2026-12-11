"""Management commands:  python manage.py <command>

  init            create .env secrets, the database and the admin user (idempotent)
  fetch-tessdata  make sure Tesseract has eng/ara/ckb language data
  download-models download the multilingual embedding model (needed once; offline afterwards)
  create-admin    create or reset an admin user:  python manage.py create-admin <username> <password>
"""
import sys


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "init"
    if cmd == "init":
        from app import create_app
        create_app({"START_WORKER": False})
        print("database and .env ready")
    elif cmd == "fetch-tessdata":
        from app.services.extraction.ocr_setup import ensure_tessdata
        print(ensure_tessdata())
    elif cmd == "download-models":
        from app.services.local.embeddings import cache_dir, download_model, model_files_present
        print(download_model())
        if not model_files_present(cache_dir()):     # lets run.bat/run.sh warn and a Docker build fail
            return 1
    elif cmd == "create-admin":
        from app import create_app
        from app.extensions import db
        from app.models import User
        app = create_app({"START_WORKER": False})
        with app.app_context():
            name, pw = argv[2], argv[3]
            u = User.query.filter_by(username=name).first() or User(username=name)
            u.role = "admin"
            u.set_password(pw)
            db.session.add(u)
            db.session.commit()
            print(f"admin '{name}' saved")
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

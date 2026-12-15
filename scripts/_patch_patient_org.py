from pathlib import Path

path = Path("app/api/v1/patient_api.py")
text = path.read_text(encoding="utf-8")

replacements = [
    (
        "def get_patient(patient_id: int, _=Depends(require_roles(READ_ROLES))):\n        with connect() as db: return _serialize_patient(_patient_or_404(db, patient_id))",
        "def get_patient(patient_id: int, user=Depends(require_roles(READ_ROLES))):\n        with connect() as db: return _serialize_patient(_patient_or_404(db, patient_id, user))",
    ),
    (
        "def medical_history(patient_id: int, _=Depends(require_roles(READ_ROLES))):\n        with connect() as db:\n            _patient_or_404(db, patient_id)",
        "def medical_history(patient_id: int, user=Depends(require_roles(READ_ROLES))):\n        with connect() as db:\n            _patient_or_404(db, patient_id, user)",
    ),
    (
        "def patient_cases(patient_id: int, search: str=\"\", status: str|None=None, date_from: date|None=None, date_to: date|None=None, page:int=Query(1,ge=1), page_size:int=Query(25,ge=1,le=100), _=Depends(require_roles(READ_ROLES))):",
        "def patient_cases(patient_id: int, search: str=\"\", status: str|None=None, date_from: date|None=None, date_to: date|None=None, page:int=Query(1,ge=1), page_size:int=Query(25,ge=1,le=100), user=Depends(require_roles(READ_ROLES))):",
    ),
    (
        "def tests(patient_id:int,page:int=Query(1,ge=1),page_size:int=Query(25,ge=1,le=100),_=Depends(require_roles(READ_ROLES))):",
        "def tests(patient_id:int,page:int=Query(1,ge=1),page_size:int=Query(25,ge=1,le=100),user=Depends(require_roles(READ_ROLES))):",
    ),
    (
        "def reports(patient_id:int,_=Depends(require_roles(READ_ROLES))):",
        "def reports(patient_id:int,user=Depends(require_roles(READ_ROLES))):",
    ),
    (
        "def slides(patient_id:int,_=Depends(require_roles(READ_ROLES))):",
        "def slides(patient_id:int,user=Depends(require_roles(READ_ROLES))):",
    ),
    (
        "def notes(patient_id:int,case_id:int|None=None,_=Depends(require_roles(READ_ROLES))):",
        "def notes(patient_id:int,case_id:int|None=None,user=Depends(require_roles(READ_ROLES))):",
    ),
    (
        "def documents(patient_id:int,_=Depends(require_roles(READ_ROLES))):",
        "def documents(patient_id:int,user=Depends(require_roles(READ_ROLES))):",
    ),
    (
        'def timeline(patient_id:int,event_type:str|None=None,date_from:datetime|None=None,date_to:datetime|None=None,order:str=Query("desc",pattern=r"^(asc|desc)$"),page:int=Query(1,ge=1),page_size:int=Query(30,ge=1,le=100),_=Depends(require_roles(READ_ROLES))):',
        'def timeline(patient_id:int,event_type:str|None=None,date_from:datetime|None=None,date_to:datetime|None=None,order:str=Query("desc",pattern=r"^(asc|desc)$"),page:int=Query(1,ge=1),page_size:int=Query(30,ge=1,le=100),user=Depends(require_roles(READ_ROLES))):',
    ),
]

for old, new in replacements:
    if old not in text:
        print("MISS:", old[:80].replace("\n", " "))
    else:
        text = text.replace(old, new)

text = text.replace("_patient_or_404(db, patient_id)", "_patient_or_404(db, patient_id, user)")
text = text.replace("_patient_or_404(db,patient_id)", "_patient_or_404(db,patient_id,user)")

# Avoid double user args
text = text.replace("_patient_or_404(db, patient_id, user, user)", "_patient_or_404(db, patient_id, user)")
text = text.replace("_patient_or_404(db,patient_id,user,user)", "_patient_or_404(db,patient_id,user)")

text = text.replace(
    "def complete_profile_data(db,patient_id:int):\n        patient=_serialize_patient(_patient_or_404(db,patient_id,user))",
    "def complete_profile_data(db,patient_id:int,user=None):\n        patient=_serialize_patient(_patient_or_404(db,patient_id,user))",
)
text = text.replace(
    "def complete_profile_data(db, patient_id: int):\n        patient=_serialize_patient(_patient_or_404(db, patient_id, user))",
    "def complete_profile_data(db, patient_id: int, user=None):\n        patient=_serialize_patient(_patient_or_404(db, patient_id, user))",
)

text = text.replace("complete_profile_data(db, patient_id)", "complete_profile_data(db, patient_id, user)")
text = text.replace("complete_profile_data(db,patient_id)", "complete_profile_data(db,patient_id,user)")
text = text.replace("complete_profile_data(db, patient_id, user, user)", "complete_profile_data(db, patient_id, user)")
text = text.replace("complete_profile_data(db,patient_id,user,user)", "complete_profile_data(db,patient_id,user)")

path.write_text(text, encoding="utf-8")
print("patched")

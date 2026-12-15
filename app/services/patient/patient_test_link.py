"""Create / sync patient_tests rows when pathology cases are created."""


def ensure_patient_test_for_case(
    db,
    *,
    patient_id: int,
    case_pk: int,
    case_code: str,
    description: str = "",
    actor_username: str,
):
    """Insert a patient_tests row linked to the case, or return the existing one.

    order_date is set from the case created_at. test_name uses the case description
    when present, otherwise a pathology case label.
    """
    existing = db.execute(
        "SELECT id FROM patient_tests WHERE case_id = ?",
        (case_pk,),
    ).fetchone()
    if existing:
        return existing["id"]

    case_row = db.execute(
        "SELECT created_at FROM cases WHERE id = ?",
        (case_pk,),
    ).fetchone()
    order_date = case_row["created_at"] if case_row else None

    test_identifier = (case_code or f"CASE-{case_pk}").strip()[:120]
    by_identifier = db.execute(
        "SELECT id FROM patient_tests WHERE patient_id = ? AND test_identifier = ?",
        (patient_id, test_identifier),
    ).fetchone()
    if by_identifier:
        db.execute(
            """
            UPDATE patient_tests
            SET case_id = ?, order_date = COALESCE(order_date, ?),
                updated_by = ?, updated_at = SYSUTCDATETIME()
            WHERE id = ?
            """,
            (case_pk, order_date, actor_username, by_identifier["id"]),
        )
        return by_identifier["id"]

    test_name = (description or "").strip() or f"Pathology case {case_code}"
    test_name = test_name[:255]
    return db.execute(
        """
        INSERT INTO patient_tests (
            patient_id, case_id, test_identifier, test_name, test_category,
            order_date, status, source_system, created_by, updated_by
        ) VALUES (?, ?, ?, ?, 'Pathology', ?, 'Ordered', 'Digital Pathology', ?, ?)
        """,
        (
            patient_id,
            case_pk,
            test_identifier,
            test_name,
            order_date,
            actor_username,
            actor_username,
        ),
    ).lastrowid

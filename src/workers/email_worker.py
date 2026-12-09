"""Email background worker placeholder — wire to mail templates under /mail."""

import logging

logger = logging.getLogger("pathology.email_worker")


def send_templated_email(template_name: str, to_address: str, context: dict | None = None) -> None:
    logger.info("email.enqueue template=%s to=%s keys=%s", template_name, to_address, list((context or {}).keys()))

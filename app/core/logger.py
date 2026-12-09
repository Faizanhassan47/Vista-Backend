"""Shared logging helpers."""

import logging


def get_logger(name: str = "pathology") -> logging.Logger:
    return logging.getLogger(name)

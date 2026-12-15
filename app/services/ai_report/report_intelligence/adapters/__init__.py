"""Model-specific adapters that emit standardized report findings."""

from app.services.ai_report.report_intelligence.adapters.camelyon import adapt_camelyon_analysis
from app.services.ai_report.report_intelligence.adapters.grandqc import adapt_grandqc_analysis
from app.services.ai_report.report_intelligence.adapters.hovernet import adapt_hovernet_analysis
from app.services.ai_report.report_intelligence.adapters.kongnet import adapt_kongnet_analysis
from app.services.ai_report.report_intelligence.adapters.measurements import adapt_evidence_finding

ADAPTERS_BY_FEATURE = {
    "HOVERNET": adapt_hovernet_analysis,
    "MITOTIC_DETECTION": adapt_kongnet_analysis,
    "CAMELYON_TUMOR_DETECTION": adapt_camelyon_analysis,
    "SLIDE_QUALITY_CONTROL": adapt_grandqc_analysis,
}

# Radiology adapters stay disabled until validated inference outputs exist.
DISABLED_RADIOLOGY_FEATURES = {
    "NEUROMRI_SLICE_CLASSIFICATION",
    "TOTALSEGMENTATOR",
    "MONAI_LUNG_NODULE",
    "TORCHXRAYVISION",
}

__all__ = [
    "ADAPTERS_BY_FEATURE",
    "DISABLED_RADIOLOGY_FEATURES",
    "adapt_evidence_finding",
    "adapt_hovernet_analysis",
    "adapt_kongnet_analysis",
    "adapt_camelyon_analysis",
    "adapt_grandqc_analysis",
]

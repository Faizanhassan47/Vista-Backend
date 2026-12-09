"""Deterministic, rule-based medical narrative from structured findings.

Does not invent anatomy, measurements, or diagnoses. Falls back to listing facts.
"""

from __future__ import annotations

from typing import Iterable


def _pct(part: int, total: int) -> str:
    if total <= 0:
        return "n/a"
    return f"{(100.0 * part / total):.1f}%"


def narrate_hovernet(facts: dict) -> str:
    total = int(facts.get("total_nuclei") or 0)
    neoplastic = int(facts.get("neoplastic_nuclei") or 0)
    inflammatory = int(facts.get("inflammatory_nuclei") or 0)
    connective = int(facts.get("connective_nuclei") or 0)
    necrotic = int(facts.get("necrotic_nuclei") or 0)
    non_neo = int(facts.get("non_neoplastic_epithelial_nuclei") or 0)
    slide = facts.get("slide_label") or "the selected region"
    density = facts.get("nuclear_density_per_mm2")

    sentence = (
        f"Quantitative analysis of {slide} identified {total:,} nuclei, including "
        f"{neoplastic:,} classified as neoplastic ({_pct(neoplastic, total)}), "
        f"{inflammatory:,} as inflammatory ({_pct(inflammatory, total)}), "
        f"{connective:,} as connective ({_pct(connective, total)}), "
        f"{necrotic:,} as necrotic ({_pct(necrotic, total)}), and "
        f"{non_neo:,} as non-neoplastic epithelial ({_pct(non_neo, total)})."
    )
    if density is not None:
        sentence += f" Nuclear density was {float(density):.2f} nuclei/mm² where calibration was available."
    sentence += " Class labels reflect uncalibrated model output and require pathologist review."
    return sentence


def narrate_kongnet(facts: dict) -> str:
    count = int(facts.get("mitotic_candidates") or 0)
    slide = facts.get("slide_label") or "the selected region"
    density = facts.get("candidate_density_per_mm2")
    sentence = (
        f"KongNet-Det reported {count:,} mitotic figure candidate"
        f"{'' if count == 1 else 's'} on {slide}."
    )
    if density is not None:
        sentence += f" Candidate density was {float(density):.2f} per mm² where calibrated."
    sentence += " Candidates are research detections only and are not confirmed mitoses."
    return sentence


def narrate_camelyon(facts: dict) -> str:
    slide = facts.get("slide_label") or "the selected region"
    patches = facts.get("positive_patches")
    mean_score = facts.get("mean_tumor_score")
    parts = [f"CAMELYON tumor-probability analysis on {slide}"]
    if patches is not None:
        parts.append(f"flagged {int(patches):,} positive patch{'es' if int(patches) != 1 else ''}")
    if mean_score is not None:
        parts.append(f"with mean uncalibrated score {float(mean_score):.3f}")
    sentence = " ".join(parts) + "."
    sentence += " Heatmap scores are research-use only and do not establish a tumor diagnosis."
    return sentence


def narrate_grandqc(facts: dict) -> str:
    slide = facts.get("slide_label") or "the slide"
    polygons = int(facts.get("artifact_polygons") or 0)
    return (
        f"GrandQC quality assessment on {slide} produced {polygons:,} artifact region"
        f"{'' if polygons == 1 else 's'}. Quality findings inform technical review and are not a diagnosis."
    )


def narrate_evidence_item(item: dict) -> str:
    facts = item.get("narrative_facts") or {}
    slide = facts.get("slide_label") or "Unlabelled slide"
    stain = f" ({facts['stain']})" if facts.get("stain") else ""
    score = item.get("score")
    score_text = f"; uncalibrated score {float(score):.3f}" if score is not None else ""
    return (
        f"- {slide}{stain}: {item.get('finding_type')} "
        f"({item.get('label') or 'unlabelled'}) via {item.get('source_model')} "
        f"{item.get('model_version') or ''} [{item.get('review_status')}]{score_text}; "
        f"evidence #{item.get('evidence_finding_id')}."
    )


def narrate_fusion_group(group: dict) -> list[str]:
    slide = group.get("slide_label") or "Unlabelled slide"
    stain = f" ({group['stain']})" if group.get("stain") else ""
    why = "; ".join(group.get("why") or []) or "No rationale recorded"
    lines = [
        f"- {slide}{stain}: fusion {group.get('group_key')} classified as "
        f"{group.get('classification')} (run #{group.get('run_id')}, group #{group.get('id')}).",
        f"  Why: {why}",
    ]
    for member in group.get("members") or []:
        lines.append(
            f"  · member evidence #{member.get('evidence_finding_id')}: "
            f"{member.get('finding_type')} / {member.get('label')} "
            f"[{member.get('review_status')}] score={member.get('score')} "
            f"({member.get('score_calibration_status')})"
        )
    return lines


def generate_microscopic_narrative(
    *,
    standardized_findings: Iterable[dict],
    quantitative_findings: Iterable[dict],
    fusion_groups: Iterable[dict],
) -> str:
    lines = [
        "AI-ASSISTED MICROSCOPIC FINDINGS DRAFT",
        (
            "Research-use output only. Content limited to pathologist-verified Evidence Map findings, "
            "verified fusion context, and stored quantitative analyses. Model scores are uncalibrated; "
            "this draft is not a diagnosis."
        ),
        "",
    ]

    quantitative = [q for q in quantitative_findings if q.get("report_eligible")]
    if quantitative:
        lines.append("Quantitative analysis summaries")
        for item in quantitative:
            ftype = item.get("finding_type")
            facts = item.get("narrative_facts") or {}
            if ftype == "nuclei_quantitation":
                lines.append(narrate_hovernet(facts))
            elif ftype == "mitotic_candidates":
                lines.append(narrate_kongnet(facts))
            elif ftype == "tumor_region_candidates":
                lines.append(narrate_camelyon(facts))
            elif ftype == "slide_quality":
                lines.append(narrate_grandqc(facts))
            else:
                lines.append(
                    f"{item.get('source_model')}: {item.get('label') or item.get('finding_type')} "
                    f"(analysis reference {item.get('finding_id')})."
                )
        lines.append("")

    standardized = list(standardized_findings)
    if standardized:
        lines.append("Verified evidence findings")
        for item in standardized:
            lines.append(narrate_evidence_item(item))

    groups = list(fusion_groups)
    if groups:
        lines.append("")
        lines.append("Verified fusion context (slide-scoped; not cross-slide tissue identity)")
        for group in groups:
            lines.extend(narrate_fusion_group(group))

    lines.append("")
    lines.append(
        "Cross-slide note: Findings from different slides are listed separately and are not "
        "asserted to represent the same tissue region without validated registration."
    )
    return "\n".join(lines)

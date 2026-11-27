"""Map NovaScan PR evidence to SOC 2 and ISO/IEC 27001:2022 controls.

This produces *supporting evidence* for an auditor (change-management and
code-review records). It does not by itself make an organization compliant.
"""
import csv
import io
from datetime import datetime
from typing import Dict, List, Optional

CONTROLS = {
    "SOC2-CC8.1": "SOC 2 CC8.1: Changes to infrastructure and software are authorized, tested, approved and implemented",
    "SOC2-CC7.1": "SOC 2 CC7.1: Detection of configuration changes and newly discovered vulnerabilities",
    "SOC2-CC7.2": "SOC 2 CC7.2: Monitoring system components for anomalies indicative of threats",
    "SOC2-CC7.3": "SOC 2 CC7.3: Security events are evaluated to determine whether they are incidents",
    "SOC2-CC6.1": "SOC 2 CC6.1: Logical access security, including protection of credentials",
    "ISO-A.8.32": "ISO 27001 A.8.32: Change management",
    "ISO-A.8.28": "ISO 27001 A.8.28: Secure coding",
    "ISO-A.8.29": "ISO 27001 A.8.29: Security testing in development and acceptance",
    "ISO-A.8.8": "ISO 27001 A.8.8: Management of technical vulnerabilities",
    "ISO-A.5.17": "ISO 27001 A.5.17: Authentication information",
    "ISO-A.5.25": "ISO 27001 A.5.25: Assessment and decision on information security events",
}

EXCEPTION_LABELS = {
    "merged_without_approval": "Merged without an approving review",
    "merged_with_failing_check": "Merged while the NovaScan check was failing",
    "high_risk_without_ticket": "High-risk change (>= 7) with no tracking ticket",
    "analysis_failed": "Risk analysis did not complete",
}


def controls_for_scan(scan: Dict) -> List[str]:
    controls = ["SOC2-CC8.1", "ISO-A.8.32", "ISO-A.8.29"]  # every analysed PR is change evidence
    scanners = {f.get("scanner") for f in scan.get("scanner_findings") or []}
    if "sast" in scanners:
        controls += ["ISO-A.8.28"]
    if "dependencies" in scanners:
        controls += ["SOC2-CC7.1", "ISO-A.8.8"]
    if "secrets" in scanners:
        controls += ["SOC2-CC6.1", "ISO-A.5.17"]
    score = scan.get("risk_score")
    if score is not None and int(score) >= 4:
        controls += ["SOC2-CC7.2"]
    deliveries = scan.get("deliveries") or {}
    if (deliveries.get("jira") or {}).get("url") or (scan.get("feedback") or {}).get("verdict"):
        controls += ["SOC2-CC7.3", "ISO-A.5.25"]
    return sorted(set(controls), key=list(CONTROLS).index)


def exceptions_for_scan(scan: Dict) -> List[str]:
    out = []
    if scan.get("analysis_status") == "failed":
        out.append("analysis_failed")
    merge = scan.get("merge") or {}
    if merge.get("merged_at"):
        if merge.get("reviews_available") and not merge.get("approval_count"):
            out.append("merged_without_approval")
        if (scan.get("check_run") or {}).get("conclusion") == "failure" and (scan.get("feedback") or {}).get("verdict") != "false_positive":
            out.append("merged_with_failing_check")
    score = scan.get("risk_score")
    if score is not None and int(score) >= 7 and not ((scan.get("deliveries") or {}).get("jira") or {}).get("url"):
        out.append("high_risk_without_ticket")
    return out


def _fmt_ts(value) -> str:
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M UTC")
    return str(value or "")


def evidence_row(scan: Dict, project_names: Optional[Dict[str, str]] = None) -> Dict:
    counts = scan.get("scanner_counts") or {}
    findings = scan.get("scanner_findings") or []
    merge = scan.get("merge") or {}
    feedback = scan.get("feedback") or {}
    deliveries = scan.get("deliveries") or {}
    cves = sorted({f["cve"] for f in findings if f.get("cve")})
    return {
        "evidence_id": str(scan.get("_id", "")),
        "analysed_at": _fmt_ts(scan.get("timestamp")),
        "project": (project_names or {}).get(str(scan.get("project_id")), str(scan.get("project_id") or "")),
        "repository": scan.get("repo") or "",
        "pr_number": scan.get("pr_id") or "",
        "pr_title": scan.get("pr_title") or "",
        "author": scan.get("author") or "",
        "pr_url": scan.get("pr_url") or "",
        "risk_score": "" if scan.get("risk_score") is None else scan.get("risk_score"),
        "analysis_status": scan.get("analysis_status") or "complete",
        "check_conclusion": (scan.get("check_run") or {}).get("conclusion") or "",
        "critical_findings": counts.get("critical", 0),
        "high_findings": counts.get("high", 0),
        "medium_findings": counts.get("medium", 0),
        "low_findings": counts.get("low", 0),
        "secrets_detected": sum(1 for f in findings if f.get("scanner") == "secrets"),
        "cves": " ".join(cves),
        "approvers": " ".join(merge.get("approvers") or []),
        "approval_count": merge.get("approval_count", "") if merge.get("reviews_available") else "",
        "merged_at": _fmt_ts(merge.get("merged_at")),
        "merged_by": merge.get("merged_by") or "",
        "reviewer_verdict": feedback.get("verdict") or "",
        "verdict_by": feedback.get("by") or "",
        "jira_ticket": (deliveries.get("jira") or {}).get("url") or "",
        "notion_report": (deliveries.get("notion") or {}).get("url") or "",
        "soc2_controls": " ".join(c.replace("SOC2-", "") for c in controls_for_scan(scan) if c.startswith("SOC2")),
        "iso27001_controls": " ".join(c.replace("ISO-", "") for c in controls_for_scan(scan) if c.startswith("ISO")),
        "exceptions": "; ".join(EXCEPTION_LABELS[e] for e in exceptions_for_scan(scan)),
    }


def build_summary(scans: List[Dict]) -> Dict:
    control_counts = {c: 0 for c in CONTROLS}
    exception_counts = {e: 0 for e in EXCEPTION_LABELS}
    merged = approved = flagged = scored = 0
    for scan in scans:
        for c in controls_for_scan(scan):
            control_counts[c] += 1
        for e in exceptions_for_scan(scan):
            exception_counts[e] += 1
        merge = scan.get("merge") or {}
        if merge.get("merged_at"):
            merged += 1
            if merge.get("approval_count"):
                approved += 1
        if scan.get("risk_score") is not None:
            scored += 1
            if int(scan["risk_score"]) >= 4:
                flagged += 1
    return {
        "total_changes": len(scans),
        "analysed": scored,
        "flagged": flagged,
        "merged": merged,
        "merged_with_approval": approved,
        "approval_rate": round(approved / merged, 3) if merged else None,
        "controls": [{"id": c, "label": CONTROLS[c], "evidence_count": n} for c, n in control_counts.items()],
        "exceptions": [{"id": e, "label": EXCEPTION_LABELS[e], "count": n} for e, n in exception_counts.items()],
    }


def render_csv(rows: List[Dict]) -> str:
    buffer = io.StringIO()
    fieldnames = list(rows[0].keys()) if rows else list(evidence_row({}).keys())
    writer = csv.DictWriter(buffer, fieldnames=fieldnames)
    writer.writeheader()
    for row in rows:
        # Neutralise spreadsheet formula injection from PR titles/author names.
        writer.writerow({k: ("'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v) for k, v in row.items()})
    return buffer.getvalue()


def render_pdf(org_name: str, period: str, summary: Dict, rows: List[Dict]) -> bytes:
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("PDF export requires the 'reportlab' package") from exc

    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=7, leading=8.5)
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm, title=f"NovaScan compliance evidence: {org_name}")
    grid = TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#c8ccd4")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ])
    story = [
        Paragraph(f"Change management &amp; code review evidence: {org_name}", styles["Title"]),
        Paragraph(f"Period: {period} &nbsp;·&nbsp; Generated {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')} by NovaScan", styles["Normal"]),
        Spacer(1, 4 * mm),
        Paragraph(
            "This report lists every pull request NovaScan analysed in the period, with its automated risk assessment, "
            "deterministic security scan results, reviewer approvals and follow-up tickets. It is supporting evidence for the "
            "controls listed below; control design and operating effectiveness are assessed by your auditor.", styles["BodyText"]),
        Spacer(1, 4 * mm),
    ]
    rate = summary.get("approval_rate")
    stats = [["Changes analysed", "Flagged (score ≥ 4)", "Merged", "Merged with approval", "Approval rate"],
             [summary["total_changes"], summary["flagged"], summary["merged"], summary["merged_with_approval"],
              f"{rate * 100:.0f}%" if rate is not None else "n/a"]]
    story += [Table(stats, style=grid, hAlign="LEFT"), Spacer(1, 5 * mm)]
    story.append(Paragraph("Control coverage", styles["Heading2"]))
    story.append(Table([["Control", "Evidence records"]] + [[Paragraph(c["label"], small), c["evidence_count"]] for c in summary["controls"]],
                       colWidths=[200 * mm, 30 * mm], style=grid, hAlign="LEFT"))
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph("Exceptions", styles["Heading2"]))
    story.append(Table([["Exception", "Count"]] + [[e["label"], e["count"]] for e in summary["exceptions"]],
                       colWidths=[200 * mm, 30 * mm], style=grid, hAlign="LEFT"))
    story.append(PageBreak())
    story.append(Paragraph("Evidence log", styles["Heading2"]))
    header = ["Analysed", "Repository / PR", "Author", "Score", "Check", "Findings C/H/M/L", "Approvers", "Merged", "Ticket", "Controls", "Exceptions"]
    body = []
    for r in rows:
        body.append([
            Paragraph(r["analysed_at"], small),
            Paragraph(f"{r['repository']} #{r['pr_number']}<br/>{_escape(r['pr_title'])[:90]}", small),
            Paragraph(_escape(r["author"]), small),
            r["risk_score"],
            r["check_conclusion"],
            f"{r['critical_findings']}/{r['high_findings']}/{r['medium_findings']}/{r['low_findings']}",
            Paragraph(_escape(r["approvers"]) or "—", small),
            Paragraph(r["merged_at"] or "—", small),
            Paragraph("yes" if r["jira_ticket"] else "—", small),
            Paragraph(f"{r['soc2_controls']}<br/>{r['iso27001_controls']}", small),
            Paragraph(_escape(r["exceptions"]) or "—", small),
        ])
    widths = [22, 52, 22, 11, 16, 20, 26, 22, 12, 34, 36]
    story.append(Table([header] + body, colWidths=[w * mm for w in widths], style=grid, repeatRows=1))
    doc.build(story)
    return buffer.getvalue()


def _escape(text: str) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

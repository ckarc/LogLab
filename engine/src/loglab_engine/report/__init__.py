# SPDX-FileCopyrightText: 2026 LabLog contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""The printed reports of a log: PDFs to keep, share or hang on the wall."""

from loglab_engine.report.log_report import write_log_report
from loglab_engine.report.stats_report import write_stats_report
from loglab_engine.report.subject import Goal, Goals, ReportQso, Subject

__all__ = ["Goal", "Goals", "ReportQso", "Subject", "write_log_report", "write_stats_report"]

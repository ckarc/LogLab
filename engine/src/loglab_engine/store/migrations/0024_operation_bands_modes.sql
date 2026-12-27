-- SPDX-FileCopyrightText: 2026 LabLog contributors
-- SPDX-License-Identifier: AGPL-3.0-only

-- The bands and modes an operation takes QSOs on, picked when it is set up
-- from those its overlay's rules allow. The Engine refuses a QSO in the
-- operation on any other band or mode. NULL takes any, as every operation
-- set up before this did. A list is never empty: an operation that takes
-- nothing would take no QSO at all.

ALTER TABLE workspace.operation
    ADD COLUMN bands text[],
    ADD COLUMN modes text[],
    ADD CONSTRAINT operation_bands CHECK (bands IS NULL OR cardinality(bands) > 0),
    ADD CONSTRAINT operation_modes CHECK (modes IS NULL OR cardinality(modes) > 0);

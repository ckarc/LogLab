-- SPDX-FileCopyrightText: 2026 LabLog contributors
-- SPDX-License-Identifier: AGPL-3.0-only

-- Room in a saved layout for how the operator arranged the page in every
-- overlay, not only a few of them. Still a limit: a layout is a client's input
-- (Principle XII).

ALTER TABLE workspace.layout
    DROP CONSTRAINT layout_layout_check,
    ADD CONSTRAINT layout_layout_check
        CHECK (jsonb_typeof(layout) = 'object' AND octet_length(layout::text) <= 131072);

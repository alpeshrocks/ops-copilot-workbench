import { useEffect, useRef } from "react";
import type { CitedSpan } from "../types";

interface DocumentViewerProps {
  caseId: string | null;
  documentText: string;
  citations: Record<string, CitedSpan>;
  activeField: string | null;
  onSelectField: (field: string) => void;
}

interface LineSegment {
  text: string;
  field: string | null;
}

function segmentLine(
  lineText: string,
  lineStartOffset: number,
  spans: Array<{ field: string; span: CitedSpan }>,
): LineSegment[] {
  const lineEndOffset = lineStartOffset + lineText.length;
  const overlapping = spans
    .filter(
      (entry) =>
        entry.span.verified &&
        entry.span.char_end > lineStartOffset &&
        entry.span.char_start < lineEndOffset,
    )
    .sort((a, b) => a.span.char_start - b.span.char_start);

  if (overlapping.length === 0) {
    return [{ text: lineText, field: null }];
  }

  const segments: LineSegment[] = [];
  let cursor = lineStartOffset;
  for (const entry of overlapping) {
    const start = Math.max(lineStartOffset, entry.span.char_start);
    const end = Math.min(lineEndOffset, entry.span.char_end);
    if (start < cursor) continue;
    if (start > cursor) {
      segments.push({
        text: lineText.slice(cursor - lineStartOffset, start - lineStartOffset),
        field: null,
      });
    }
    segments.push({
      text: lineText.slice(start - lineStartOffset, end - lineStartOffset),
      field: entry.field,
    });
    cursor = end;
  }
  if (cursor < lineEndOffset) {
    segments.push({
      text: lineText.slice(cursor - lineStartOffset),
      field: null,
    });
  }
  return segments;
}

export function DocumentViewer({
  caseId,
  documentText,
  citations,
  activeField,
  onSelectField,
}: DocumentViewerProps) {
  const activeMarkRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (activeField && activeMarkRef.current) {
      activeMarkRef.current.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [activeField, caseId]);

  const spanEntries = Object.entries(citations).map(([field, span]) => ({ field, span }));
  const lines = documentText.split("\n");
  let runningOffset = 0;

  return (
    <section className="pane" aria-label="Source Document Viewer">
      <div className="pane-header">
        <span className="pane-title">Source Document Viewer</span>
        <span className="muted-note mono">{caseId ?? "—"}</span>
      </div>
      <div className="pane-body">
        {!documentText ? (
          <p className="muted-note">No document loaded.</p>
        ) : (
          <div className="doc-view">
            {lines.map((line, index) => {
              const lineOffset = runningOffset;
              runningOffset += line.length + 1;
              const isSectionHeader = line.startsWith("[SECTION:");
              const segments = segmentLine(line, lineOffset, spanEntries);

              return (
                <div
                  key={`${caseId}-L${index + 1}`}
                  className={`doc-line${isSectionHeader ? " section-hdr" : ""}`}
                >
                  <span className="doc-lineno">{index + 1}</span>
                  <span>
                    {segments.length === 0 || (segments.length === 1 && !segments[0].text)
                      ? " "
                      : segments.map((seg, segIdx) =>
                          seg.field ? (
                            <mark
                              key={`${index}-${segIdx}-${seg.field}`}
                              ref={seg.field === activeField ? activeMarkRef : undefined}
                              className={`doc-mark${seg.field === activeField ? " active" : ""}`}
                              title={`Citation: ${seg.field}`}
                              onClick={() => onSelectField(seg.field as string)}
                            >
                              {seg.text}
                            </mark>
                          ) : (
                            <span key={`${index}-${segIdx}`}>{seg.text}</span>
                          ),
                        )}
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}

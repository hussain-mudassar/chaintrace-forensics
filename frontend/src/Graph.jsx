import { useMemo, useState } from "react";
import EvidencePath from "./EvidencePath.jsx";
import { buildPath } from "./evidence.js";

// Stand-in: the Workspace builder replaces this file (evidence path plus the Cytoscape view of all addresses).
export default function Graph({ report, selected, onSelect, draw }) {
  const [expanded, setExpanded] = useState(false);
  const path = useMemo(() => buildPath(report, { finding: selected, expanded }), [report, selected, expanded]);
  return (
    <EvidencePath path={path} report={report} selected={selected} onSelect={onSelect} draw={draw} title="Evidence path"
                  onExpand={() => setExpanded(true)} onOpenGroup={() => {}} />
  );
}

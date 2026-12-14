"""Render observable application execution events as a Graphviz flowchart."""
import json
import streamlit as st


STYLES = {
    "input": ("#475569", "#F1F5F9", "box"),
    "llm": ("#2563EB", "#EFF6FF", "box"),
    "tool": ("#7C3AED", "#F5F3FF", "box"),
    "decision": ("#B45309", "#FFFBEB", "box"),
    "success": ("#15803D", "#F0FDF4", "box"),
    "error": ("#B91C1C", "#FEF2F2", "box"),
}


def render_execution_flow(events):
    if not events:
        return
    lines = [
        'digraph execution {',
        'graph [rankdir=TB, bgcolor="transparent", pad=0.15, nodesep=0.25, ranksep=0.35];',
        'node [fontname="Arial", fontsize=11, fontcolor="#172033", style="rounded,filled", margin="0.20,0.12", penwidth=1.4];',
        'edge [color="#64748B", arrowsize=0.65, penwidth=1.2];',
    ]
    for i, event in enumerate(events):
        border, fill, shape = STYLES.get(event.get("kind"), STYLES["input"])
        label = event.get("title", "Event")
        if event.get("detail"):
            label += "\n" + str(event["detail"])
        if event.get("duration_ms") is not None:
            label += f"\n{event['duration_ms'] / 1000:.2f} s"
        lines.append(f'n{i} [label={json.dumps(label, ensure_ascii=False)}, color="{border}", fillcolor="{fill}", shape={shape}];')
        if i:
            lines.append(f'n{i-1} -> n{i};')
    lines.append('}')
    with st.expander("Agent execution flow", expanded=True):
        st.graphviz_chart("\n".join(lines))
        st.caption("Observed application events, not private model reasoning.")

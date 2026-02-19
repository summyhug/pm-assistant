"""
Dash Web UI for the AI Project Manager Agent.

Run:
    cd modular_pm_agent && python app.py
Open:
    http://localhost:8050
"""

import uuid
from datetime import datetime, timedelta

import dash
import dash_bootstrap_components as dbc
import plotly.express as px
import pandas as pd
from dash import dcc, html, Input, Output, State, ALL, callback_context, no_update

# ---------------------------------------------------------------------------
# App initialisation
# ---------------------------------------------------------------------------
app = dash.Dash(
    __name__,
    external_stylesheets=[dbc.themes.FLATLY],
    suppress_callback_exceptions=True,
)
app.title = "AI Project Manager"

# ---------------------------------------------------------------------------
# Default team
# ---------------------------------------------------------------------------
DEFAULT_TEAM = [
    {"name": "Alice", "role": "Lead Dev", "skills": "Python, LangGraph, Architecture", "seniority": "Senior"},
    {"name": "Bob", "role": "Frontend", "skills": "React, UI/UX", "seniority": "Mid"},
    {"name": "Charlie", "role": "QA", "skills": "Testing, Python", "seniority": "Junior"},
]

DEFAULT_PROJECT = "Create a secure, multi-user AI dashboard using LangGraph and React."

SENIORITY_OPTIONS = ["Junior", "Mid", "Senior", "Lead"]


# ---------------------------------------------------------------------------
# Layout helpers
# ---------------------------------------------------------------------------

def make_member_card(idx, member):
    """Return a card for one team member, keyed by idx for pattern-matching."""
    return dbc.Card(
        dbc.CardBody([
            dbc.Row([
                dbc.Col(
                    dbc.Input(
                        id={"type": "member-name", "index": idx},
                        value=member["name"], placeholder="Name", size="sm",
                    ), width=6,
                ),
                dbc.Col(
                    dbc.Input(
                        id={"type": "member-role", "index": idx},
                        value=member["role"], placeholder="Role", size="sm",
                    ), width=5,
                ),
                dbc.Col(
                    dbc.Button(
                        "\u00d7", id={"type": "remove-member", "index": idx},
                        color="danger", size="sm", outline=True,
                        className="p-0", style={"width": "28px", "height": "28px"},
                    ), width=1, className="ps-0",
                ),
            ], className="mb-2"),
            dbc.Row([
                dbc.Col(
                    dbc.Input(
                        id={"type": "member-skills", "index": idx},
                        value=member["skills"], placeholder="Skills (comma-separated)", size="sm",
                    ), width=8,
                ),
                dbc.Col(
                    dbc.Select(
                        id={"type": "member-seniority", "index": idx},
                        options=[{"label": s, "value": s} for s in SENIORITY_OPTIONS],
                        value=member["seniority"], size="sm",
                    ), width=4,
                ),
            ]),
        ]),
        className="mb-2",
        id={"type": "member-card", "index": idx},
    )


# Build initial team cards so they exist in the DOM on first load
initial_team_cards = [make_member_card(i, m) for i, m in enumerate(DEFAULT_TEAM)]

# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------

sidebar = dbc.Col([
    html.H4("AI Project Manager", className="mb-3"),
    html.Hr(),

    dbc.Label("Project Description"),
    dbc.Textarea(id="project-desc", value=DEFAULT_PROJECT, rows=4, className="mb-3"),

    dbc.Label("Team Members"),
    html.Div(initial_team_cards, id="team-container"),
    dbc.Button("+ Add Member", id="add-member-btn", color="secondary", size="sm", className="mb-3 mt-1"),

    html.Hr(),

    dbc.Label("Max Iterations"),
    dbc.Input(id="max-iter", type="number", value=2, min=1, max=5, className="mb-3"),

    dbc.Label("Temperature"),
    dcc.Slider(id="temperature", min=0, max=1, step=0.05, value=0.3,
               marks={0: "0", 0.3: "0.3", 0.5: "0.5", 0.7: "0.7", 1: "1"},
               tooltip={"placement": "bottom", "always_visible": True}),

    html.Div(className="mb-3"),
    dbc.Button("Run Agent", id="run-btn", color="primary", className="w-100 mb-2"),
    html.Div(id="status-area"),

    # Hidden stores
    dcc.Store(id="team-store", data=DEFAULT_TEAM),
    dcc.Store(id="result-store", data=None),
], width=4, className="p-4 bg-light", style={"maxHeight": "100vh", "overflowY": "auto"})

output_area = dbc.Col([
    dbc.Tabs([
        dbc.Tab(label="Gantt Chart", tab_id="tab-gantt"),
        dbc.Tab(label="Risk Analysis", tab_id="tab-risk"),
        dbc.Tab(label="Tasks", tab_id="tab-tasks"),
        dbc.Tab(label="Allocation", tab_id="tab-alloc"),
        dbc.Tab(label="Insights", tab_id="tab-insights"),
    ], id="tabs", active_tab="tab-gantt", className="mb-3"),
    dcc.Loading(
        html.Div(id="tab-content"),
        type="circle",
        fullscreen=False,
    ),
], width=8, className="p-4", style={"maxHeight": "100vh", "overflowY": "auto"})

app.layout = dbc.Container(
    dbc.Row([sidebar, output_area]),
    fluid=True,
    className="vh-100",
)

# ---------------------------------------------------------------------------
# Callbacks – team management
# ---------------------------------------------------------------------------

@app.callback(
    Output("team-container", "children"),
    Output("team-store", "data"),
    Input("add-member-btn", "n_clicks"),
    Input({"type": "remove-member", "index": ALL}, "n_clicks"),
    State("team-store", "data"),
    State({"type": "member-name", "index": ALL}, "value"),
    State({"type": "member-role", "index": ALL}, "value"),
    State({"type": "member-skills", "index": ALL}, "value"),
    State({"type": "member-seniority", "index": ALL}, "value"),
    prevent_initial_call=True,
)
def manage_team(add_clicks, remove_clicks, team_data,
                names, roles, skills, seniorities):
    ctx = callback_context
    triggered_id = ctx.triggered_id

    # Sync current input values back to team_data
    if names:
        for i, member in enumerate(team_data):
            if i < len(names):
                member["name"] = names[i] or ""
                member["role"] = roles[i] or ""
                member["skills"] = skills[i] or ""
                member["seniority"] = seniorities[i] or "Mid"

    if triggered_id == "add-member-btn":
        team_data.append({"name": "", "role": "", "skills": "", "seniority": "Mid"})
    elif isinstance(triggered_id, dict) and triggered_id.get("type") == "remove-member":
        rm_idx = triggered_id["index"]
        team_data = [m for j, m in enumerate(team_data) if j != rm_idx]

    # Rebuild cards with sequential indices
    cards = [make_member_card(i, m) for i, m in enumerate(team_data)]
    return cards, team_data


# ---------------------------------------------------------------------------
# Callbacks – run agent (synchronous with Loading spinner)
# ---------------------------------------------------------------------------

@app.callback(
    Output("result-store", "data"),
    Output("status-area", "children"),
    Output("tab-content", "children"),
    Input("run-btn", "n_clicks"),
    State("project-desc", "value"),
    State("team-store", "data"),
    State({"type": "member-name", "index": ALL}, "value"),
    State({"type": "member-role", "index": ALL}, "value"),
    State({"type": "member-skills", "index": ALL}, "value"),
    State({"type": "member-seniority", "index": ALL}, "value"),
    State("max-iter", "value"),
    State("temperature", "value"),
    State("tabs", "active_tab"),
    prevent_initial_call=True,
)
def run_agent(n_clicks, project_desc, team_data,
              names, roles, skills, seniorities,
              max_iter, temperature, active_tab):
    import traceback

    try:
        # Sync latest input values into team_data
        synced_team = []
        for i in range(len(names)):
            synced_team.append({
                "name": names[i] or f"Member{i}",
                "role": roles[i] or "Developer",
                "skills": skills[i] or "General",
                "seniority": seniorities[i] or "Mid",
            })

        if not synced_team:
            return no_update, dbc.Alert("Add at least one team member.", color="warning"), no_update

        # ---- Build team & state ----
        from src.models import Team, TeamMember
        from src.graph import build_graph
        from src import config, nodes
        from langchain_ollama import ChatOllama

        # Swap LLM temperature at runtime
        new_llm = ChatOllama(model=config.LLM_MODEL, temperature=float(temperature))
        config.llm = new_llm
        nodes.llm = new_llm

        team = Team(team_members=[
            TeamMember(
                name=m["name"],
                role=m["role"],
                skills=[s.strip() for s in m["skills"].split(",") if s.strip()],
                seniority=m["seniority"],
            )
            for m in synced_team
        ])

        init_state = {
            "project_description": project_desc or DEFAULT_PROJECT,
            "team": team,
            "iteration_number": 0,
            "max_iteration": int(max_iter) if max_iter else 2,
            "insights": [],
            "project_risk_score_iterations": [],
        }

        graph = build_graph()
        thread_id = f"dash_{uuid.uuid4().hex[:12]}"
        final_state = graph.invoke(init_state, {"configurable": {"thread_id": thread_id}})

        # ---- Serialise results for dcc.Store (JSON-safe) ----
        tasks_list = []
        for t in final_state["tasks"].task:
            tasks_list.append({
                "id": t.id, "task_name": t.task_name,
                "task_description": t.task_description,
                "estimated_day": t.estimated_day,
                "required_skill": t.required_skill,
            })

        schedule_list = []
        for s in final_state["schedule"].schedule:
            schedule_list.append({
                "task_name": s.task.task_name, "start_day": s.start_day, "end_day": s.end_day,
            })

        alloc_list = []
        for a in final_state["task_allocations"].task_allocations:
            alloc_list.append({
                "task_name": a.task.task_name, "member_name": a.team_member.name,
            })

        risks_list = []
        for r in final_state["risks"].risks:
            risks_list.append({
                "task_name": r.task_name, "score": r.score, "reason": r.reason,
            })

        result = {
            "tasks": tasks_list,
            "schedule": schedule_list,
            "allocations": alloc_list,
            "risks": risks_list,
            "risk_scores": final_state.get("project_risk_score_iterations", []),
            "insights": final_state.get("insights", []),
            "project_description": final_state["project_description"],
        }

        status = dbc.Alert("Agent finished successfully!", color="success")
        tab_content = _render_active_tab(active_tab, result)
        return result, status, tab_content

    except Exception as exc:
        tb = traceback.format_exc()
        print(f"[run_agent ERROR]\n{tb}")
        error_alert = dbc.Alert([
            html.Strong("Agent error: "),
            html.Span(str(exc)),
            html.Details([
                html.Summary("Full traceback"),
                html.Pre(tb, style={"fontSize": "11px", "whiteSpace": "pre-wrap"}),
            ], className="mt-2"),
        ], color="danger")
        return no_update, error_alert, no_update


# ---------------------------------------------------------------------------
# Callbacks – render tabs from result-store
# ---------------------------------------------------------------------------

@app.callback(
    Output("tab-content", "children", allow_duplicate=True),
    Input("tabs", "active_tab"),
    State("result-store", "data"),
    prevent_initial_call=True,
)
def render_tab(active_tab, result):
    if not result:
        return dbc.Alert("Run the agent to see results.", color="secondary")
    if "error" in result:
        return dbc.Alert(result["error"], color="danger")
    return _render_active_tab(active_tab, result)


def _render_active_tab(active_tab, result):
    if active_tab == "tab-gantt":
        return _render_gantt(result)
    if active_tab == "tab-risk":
        return _render_risk(result)
    if active_tab == "tab-tasks":
        return _render_tasks(result)
    if active_tab == "tab-alloc":
        return _render_allocation(result)
    if active_tab == "tab-insights":
        return _render_insights(result)
    return ""


def _render_gantt(result):
    """Build Gantt from serialised result dict."""
    start_date_base = datetime.now().replace(hour=8, minute=0, second=0, microsecond=0)
    sched_map = {s["task_name"]: s for s in result["schedule"]}
    alloc_map = {a["task_name"]: a["member_name"] for a in result["allocations"]}
    risk_scores = result.get("risk_scores", [])
    risk_display = " -> ".join(map(str, risk_scores)) if risk_scores else "N/A"

    rows = []
    for t in result["tasks"]:
        t_name = t["task_name"]
        assignee = alloc_map.get(t_name, "Unassigned")
        if t_name in sched_map:
            sd = max(0, sched_map[t_name]["start_day"])
            ed = max(sd + 1, sched_map[t_name]["end_day"])
        else:
            sd, ed = 0, 1
            assignee = f"{assignee} (Unscheduled)"
        s_date = start_date_base + timedelta(days=sd)
        duration = max(1, ed - sd)
        e_date = s_date + timedelta(days=duration)
        rows.append({
            "Task": t_name, "Start": s_date.strftime("%Y-%m-%d"),
            "Finish": e_date.strftime("%Y-%m-%d"), "Assignee": assignee,
            "Duration (Days)": duration,
            "Description": (t["task_description"][:60] + "...") if t["task_description"] else "",
        })

    if not rows:
        return dbc.Alert("No tasks to chart.", color="warning")

    df = pd.DataFrame(rows).sort_values("Start")
    fig = px.timeline(
        df, x_start="Start", x_end="Finish", y="Task", color="Assignee",
        hover_data=["Duration (Days)", "Description"],
        title=f"<b>Project Schedule</b> (Risk Score History: {risk_display})",
        template="plotly_white", height=400 + len(df) * 30,
    )
    fig.update_yaxes(autorange="reversed", title="")
    fig.update_xaxes(title="Timeline", dtick="D1", tickformat="%b %d")
    fig.update_traces(marker_line_color="rgb(8,48,107)", marker_line_width=1.5, opacity=0.9)
    fig.update_layout(
        bargap=0.2, legend_title_text="Team Member",
        font=dict(family="Arial", size=12),
        margin=dict(l=150, r=50, t=80, b=50),
    )
    return dcc.Graph(figure=fig)


def _render_risk(result):
    scores = result.get("risk_scores", [])
    risks = result.get("risks", [])

    children = []

    # Line chart
    if scores:
        df = pd.DataFrame({"Iteration": list(range(1, len(scores) + 1)), "Risk Score": scores})
        fig = px.line(df, x="Iteration", y="Risk Score", markers=True,
                      title="<b>Risk Score per Iteration</b>", template="plotly_white")
        fig.update_xaxes(dtick=1)
        children.append(dcc.Graph(figure=fig))

    # Risk details table
    if risks:
        children.append(html.H5("Risk Details", className="mt-3"))
        children.append(
            dbc.Table.from_dataframe(
                pd.DataFrame(risks), striped=True, bordered=True, hover=True, size="sm",
            )
        )

    return html.Div(children) if children else dbc.Alert("No risk data.", color="secondary")


def _render_tasks(result):
    tasks = result.get("tasks", [])
    if not tasks:
        return dbc.Alert("No tasks.", color="secondary")
    df = pd.DataFrame(tasks)
    return dbc.Table.from_dataframe(df, striped=True, bordered=True, hover=True, size="sm")


def _render_allocation(result):
    allocs = result.get("allocations", [])
    if not allocs:
        return dbc.Alert("No allocations.", color="secondary")
    df = pd.DataFrame(allocs)
    return dbc.Table.from_dataframe(df, striped=True, bordered=True, hover=True, size="sm")


def _render_insights(result):
    insights = result.get("insights", [])
    if not insights:
        return dbc.Alert("No optimiser insights (risk was low enough on first pass).", color="info")
    cards = []
    for i, text in enumerate(insights, 1):
        cards.append(
            dbc.Card(
                dbc.CardBody([
                    html.H6(f"Iteration {i} Insight", className="card-title"),
                    html.P(text, className="card-text"),
                ]),
                className="mb-2",
            )
        )
    return html.Div(cards)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    app.run(debug=True, port=8050)

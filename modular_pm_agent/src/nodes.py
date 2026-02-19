import uuid
from typing import List, Any, Optional, Annotated
from pydantic import BaseModel, Field, AliasChoices, model_validator, BeforeValidator
from src.config import llm
from src.models import (
    TaskList,
    DependencyList,
    Schedule,
    TaskSchedule,
    TaskAllocation,
    TaskAllocationList,
    Risk,
    RiskList,
)
from src.state import AgentState


# --- Helper: Universal Data Wrapper ---
def standardize_to_list(data: Any, key_alias="id") -> List[dict]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        converted = []
        for k, v in data.items():
            if isinstance(v, dict):
                new_item = {key_alias: k}
                new_item.update(v)
                converted.append(new_item)
        return converted
    return []


# --- Helper: Int Validator ---
def force_int(v):
    if v is None:
        return -1
    try:
        return int(v)
    except (ValueError, TypeError):
        return -1


SafeInt = Annotated[int, BeforeValidator(force_int)]


# --- 1. Scoper ---
def scope_decomposition_node(state: AgentState):
    print("--- Node: Scoper ---")
    team_info = "\n".join(
        [f"- {m.name} | {m.role} | Skills: {m.skills} | Seniority: {m.seniority}"
         for m in state['team'].team_members]
    )
    prompt = f"""You are a senior technical project manager. Decompose the following project into
an actionable, developer-ready task list.

PROJECT: {state['project_description']}

TEAM:
{team_info}

DECOMPOSITION RULES:
1. Create **15-20 granular, actionable tasks** — each with a clear deliverable.
2. No task may exceed **2 days**. If it would, split it into smaller pieces.
3. Write each task_description as a mini-spec: state what is built, the acceptance criteria, and any key technical decisions.
4. Assign required_skill based on what the task actually needs — match against the team's real skills listed above.
5. Order tasks logically by phase. Every plan MUST include tasks across ALL of these phases:
   - **Environment & Setup** (repo, CI/CD, dev tooling)
   - **Data Layer** (database schema, migrations, ORM/models)
   - **Backend / API** (endpoints, auth, business logic)
   - **Frontend / UI** (components, pages, state management)
   - **Integration** (connecting frontend to backend, third-party services)
   - **Testing** (unit, integration, and end-to-end tests)
   - **Security & Hardening** (auth, input validation, secrets management)
   - **Deployment & DevOps** (containerization, hosting, monitoring)
6. Ensure no single team member would be assigned more than 40% of all tasks — spread work across available skills.
7. Identify at least 2 tasks that are parallelizable (can start at the same time with no dependency on each other).

REQUIRED JSON FIELDS per task: 'task_name', 'task_description', 'estimated_day', 'required_skill'.

Return a comprehensive JSON list.
"""
    struct_llm = llm.with_structured_output(TaskList, method="json_mode")
    response = struct_llm.invoke(prompt)

    for t in response.task:
        if not t.id:
            t.id = str(uuid.uuid4())[:4]

    print(f"Generated {len(response.task)} tasks.")
    return {"tasks": response}


# --- 2. Mapper ---
def dependency_mapping_node(state: AgentState):
    print("--- Node: Mapper ---")
    tasks_fmt = "\n".join(
        [f"ID: {t.id} | Name: {t.task_name}" for t in state["tasks"].task]
    )
    prompt = f"""Map dependencies between these tasks. For each task, list which other task IDs it depends on (must finish before it can start). If a task has no dependencies, use an empty list.

TASKS:
{tasks_fmt}

Return JSON in EXACTLY this format:
{{"dependencies": [{{"task_id": "<ID>", "dependent_on": ["<other_id>", ...]}}, ...]}}

Every task must appear. Use task IDs only."""
    struct_llm = llm.with_structured_output(DependencyList, method="json_mode")
    response = struct_llm.invoke(prompt)
    return {"dependencies": response.dependencies}


# --- 3. Scheduler ---
def smart_scheduler_node(state: AgentState):
    print("--- Node: Scheduler ---")

    class SimpleSchedItem(BaseModel):
        task_id: str = Field(
            ..., validation_alias=AliasChoices("task_id", "id", "task_name")
        )
        start: SafeInt = Field(..., validation_alias=AliasChoices("start", "start_day"))
        end: SafeInt = Field(..., validation_alias=AliasChoices("end", "end_day"))

    class SimpleSched(BaseModel):
        items: List[SimpleSchedItem]

        @model_validator(mode="before")
        @classmethod
        def wrap(cls, data):
            target = data
            if isinstance(data, dict):
                for key in ["tasks", "schedule", "items", "timeline", "task_schedules", "task_schedule"]:
                    if key in data:
                        target = data[key]
                        break
            if isinstance(target, dict):
                return {"items": standardize_to_list(target, key_alias="task_id")}
            if isinstance(target, list):
                return {"items": target}
            return data

    prompt = f"""
    Schedule tasks: {state['tasks']}
    Dependencies: {state.get('dependencies')}
    
    CRITICAL INSTRUCTIONS: 
    1. Return JSON with start/end days (integers).
    2. If circular dependency detected, BREAK THE LOOP and assign best guess integer.
    3. DO NOT return null. Start day must be an integer (0, 1, 2...).
    """
    struct_llm = llm.with_structured_output(SimpleSched, method="json_mode")
    resp = struct_llm.invoke(prompt)

    task_map = {t.id: t for t in state["tasks"].task}
    task_map.update({t.task_name: t for t in state["tasks"].task})
    task_map_lower = {k.lower(): v for k, v in task_map.items()}

    final_sched = []
    for item in resp.items:
        task = task_map.get(str(item.task_id)) or task_map_lower.get(str(item.task_id).lower())
        if task:
            s = item.start if item.start >= 0 else 0
            e = item.end if item.end >= 0 else s + 1
            final_sched.append(TaskSchedule(task=task, start_day=s, end_day=e))

    return {"schedule": Schedule(schedule=final_sched)}


# --- 4. Allocator ---
def resource_allocation_node(state: AgentState):
    print("--- Node: Allocator ---")

    class SimpleAllocItem(BaseModel):
        task_id: str = Field(..., validation_alias=AliasChoices("task_id", "task_name"))
        member_name: str = Field(
            ...,
            validation_alias=AliasChoices(
                "member_name",
                "assignee",
                "allocated_to",
                "team_member",
                "assigned_to",
                "team_member_name",
            ),
        )

    class SimpleAlloc(BaseModel):
        allocs: List[SimpleAllocItem]

        @model_validator(mode="before")
        @classmethod
        def wrap(cls, data):
            target = data
            # 1. Unwrap known keys
            if isinstance(data, dict):
                for key in [
                    "allocations",
                    "allocs",
                    "assignments",
                    "task_allocation",
                    "task_allocations",
                    "team",
                ]:
                    if key in data:
                        target = data[key]
                        break

            # 2. Handle Dict/Map formats
            if isinstance(target, dict):
                # FIX: Check for "Person-Centric" grouping: {"Alice": [{"task_id": "1"}, ...]}
                # Detect if values are Lists
                first_val = next(iter(target.values()), None)
                if isinstance(first_val, list):
                    flattened = []
                    for member, tasks in target.items():
                        if isinstance(tasks, list):
                            for t in tasks:
                                if isinstance(t, str):
                                    # Plain string list: ["task_id_1", "task_id_2"]
                                    flattened.append(
                                        {"task_id": t, "member_name": member}
                                    )
                                elif isinstance(t, dict):
                                    # Dict list: [{"task_id": "1"}, ...]
                                    t_id = t.get("task_id") or t.get("id") or t.get("task")
                                    if t_id:
                                        flattened.append(
                                            {"task_id": t_id, "member_name": member}
                                        )
                    if flattened:
                        return {"allocs": flattened}

                # Case: Simple Map { "Task1": "Alice" }
                if all(isinstance(v, str) for v in target.values()):
                    return {
                        "allocs": [
                            {"task_id": k, "member_name": v} for k, v in target.items()
                        ]
                    }

                # Case: Nested Object Map { "Task1": {"assignee": "Alice"} }
                return {"allocs": standardize_to_list(target, key_alias="task_id")}

            if isinstance(target, list):
                return {"allocs": target}
            return data

    team_size = len(state['team'].team_members)
    task_count = len(state['tasks'].task)
    max_per_person = (task_count // team_size) + 2

    team_info = "\n".join(
        [f"- {m.name} | {m.role} | Skills: {m.skills} | Seniority: {m.seniority}"
         for m in state['team'].team_members]
    )
    prompt = f"""You are a resource allocation specialist. Assign each task to exactly one team member.

TASKS:
{state['tasks']}

TEAM:
{team_info}

ALLOCATION RULES:
1. **WORKLOAD BALANCE IS THE TOP PRIORITY.** Each member must get between {task_count // team_size - 1} and {max_per_person} tasks. No exceptions.
2. Match tasks to members by skill relevance — but a rough skill match with balanced workload is BETTER than a perfect skill match with imbalanced workload.
3. Junior members should get lower-risk, well-defined tasks (setup, testing, documentation).
4. Senior members should get architecture, security, and integration tasks.
5. No single team member may be assigned more than {max_per_person} tasks.
6. Use EXACT team member names as listed above.

Return JSON.
"""
    struct_llm = llm.with_structured_output(SimpleAlloc, method="json_mode")
    resp = struct_llm.invoke(prompt)

    task_map = {t.id: t for t in state["tasks"].task}
    task_map.update({t.task_name: t for t in state["tasks"].task})
    # Case-insensitive task lookup
    task_map_lower = {k.lower(): v for k, v in task_map.items()}

    member_map = {m.name: m for m in state["team"].team_members}
    # Case-insensitive member lookup
    member_map_lower = {m.name.lower(): m for m in state["team"].team_members}

    final_allocs = []
    for a in resp.allocs:
        task = task_map.get(str(a.task_id)) or task_map_lower.get(str(a.task_id).lower())
        member = member_map.get(a.member_name) or member_map_lower.get(a.member_name.lower())
        # Partial name match as last resort (e.g., "Alice Johnson" -> "Alice")
        if not member:
            for name, m in member_map.items():
                if name.lower() in a.member_name.lower() or a.member_name.lower() in name.lower():
                    member = m
                    break
        if task and member:
            final_allocs.append(TaskAllocation(task=task, team_member=member))
        elif task and not member:
            print(f"  [WARN] No team member match for '{a.member_name}' on task '{a.task_id}'")

    # Safety net: assign any tasks the LLM missed to the least-loaded member
    allocated_task_ids = {a.task.id for a in final_allocs}
    all_tasks = state["tasks"].task
    unallocated = [t for t in all_tasks if t.id not in allocated_task_ids]

    if unallocated:
        from collections import Counter
        load = Counter(a.team_member.name for a in final_allocs)
        # Ensure all members appear in the counter
        for m in state["team"].team_members:
            load.setdefault(m.name, 0)

        for t in unallocated:
            least_loaded_name = min(load, key=load.get)
            member = member_map[least_loaded_name]
            final_allocs.append(TaskAllocation(task=t, team_member=member))
            load[least_loaded_name] += 1
            print(f"  [AUTO] Assigned unmatched task '{t.task_name}' to {least_loaded_name}")

    return {"task_allocations": TaskAllocationList(task_allocations=final_allocs)}


# --- 4b. Schedule Compactor ---
def compact_schedule_node(state: AgentState):
    """Remove per-person gaps by packing each member's tasks back-to-back."""
    print("--- Node: Compactor ---")
    schedule = state["schedule"].schedule
    allocations = state["task_allocations"].task_allocations

    # Build lookup: task_id -> assigned member name
    alloc_map = {a.task.id: a.team_member.name for a in allocations}

    # Group scheduled tasks by member
    from collections import defaultdict
    by_member = defaultdict(list)
    for item in schedule:
        member = alloc_map.get(item.task.id, "Unassigned")
        by_member[member].append(item)

    # Sort each member's tasks by original start_day, then compact
    compacted = []
    for member, items in by_member.items():
        items.sort(key=lambda x: x.start_day)
        next_start = items[0].start_day  # preserve their first task's start
        for item in items:
            duration = max(1, item.end_day - item.start_day)
            compacted.append(TaskSchedule(
                task=item.task,
                start_day=next_start,
                end_day=next_start + duration,
            ))
            next_start += duration

    print(f"  Compacted schedule for {len(by_member)} members.")
    return {"schedule": Schedule(schedule=compacted)}


# --- 5. Auditor ---
def risk_audit_node(state: AgentState):
    print("--- Node: Auditor ---")

    def repair_risk_item(item: Any) -> Any:
        if isinstance(item, dict):
            if "task_name" not in item:
                if "id" in item:
                    item["task_name"] = str(item["id"])
                elif "risk_id" in item:
                    item["task_name"] = str(item["risk_id"])
            if "score" not in item and "impact" in item:
                impact_map = {"High": 8, "Medium": 5, "Low": 2}
                item["score"] = impact_map.get(item["impact"], 5)
            if "score" not in item:
                item["score"] = 5
            if "reason" not in item:
                item["reason"] = item.get("description", "No reason")
        return item

    class SimpleRisk(BaseModel):
        task_name: str = Field(
            ...,
            validation_alias=AliasChoices("task_name", "task", "name", "risk_id", "id"),
        )
        score: SafeInt = Field(
            ..., validation_alias=AliasChoices("score", "risk_score")
        )
        reason: str = Field(..., validation_alias=AliasChoices("reason", "description"))

        @model_validator(mode="before")
        @classmethod
        def fix(cls, data):
            return repair_risk_item(data)

    class SimpleRiskList(BaseModel):
        risks: List[SimpleRisk]

        @model_validator(mode="before")
        @classmethod
        def wrap(cls, data):
            target = data
            if isinstance(data, dict):
                for key in ["risks", "issues", "threats", "audit"]:
                    if key in data:
                        target = data[key]
                        break
            if isinstance(target, dict):
                return {"risks": standardize_to_list(target, key_alias="task_name")}
            if isinstance(target, list):
                return {"risks": target}
            return data

    prompt = f"Audit Plan. Schedule: {state.get('schedule')}, Allocations: {state.get('task_allocations')}. Return JSON risk list."
    struct_llm = llm.with_structured_output(SimpleRiskList, method="json_mode")
    resp = struct_llm.invoke(prompt)

    final_risks = [
        Risk(task_name=r.task_name, score=r.score, reason=r.reason) for r in resp.risks
    ]
    score = sum(r.score for r in final_risks)

    return {
        "risks": RiskList(risks=final_risks),
        "project_risk_score_iterations": state.get("project_risk_score_iterations", [])
        + [score],
        "iteration_number": state.get("iteration_number", 0) + 1,
    }


# --- 6. Optimizer ---
def optimization_insight_node(state: AgentState):
    print("--- Node: Optimizer ---")
    prompt = f"Risks: {state['risks']}. Suggest 1 concrete change to lower risk."
    insight = llm.invoke(prompt).content
    return {"insights": state.get("insights", []) + [insight]}

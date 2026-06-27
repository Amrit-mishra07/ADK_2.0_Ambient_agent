import base64
import json
import re
from typing import Any
from pydantic import BaseModel

from google.adk.workflow import Workflow, node
from google.adk.events.event import Event
from google.adk.agents import LlmAgent
from google.adk.events.request_input import RequestInput
from google.adk.agents.context import Context

from .config import AUTO_APPROVE_THRESHOLD, RISK_MODEL

class Expense(BaseModel):
    amount: float
    submitter: str
    category: str
    description: str
    date: str

class RiskAssessment(BaseModel):
    risk_factors: str
    alert_raised: bool

class ApprovalResult(BaseModel):
    expense: Expense
    status: str
    risk_assessment: RiskAssessment | None = None
    reviewer_comment: str | None = None

@node
def parse_event(ctx: Context, node_input: Any) -> Event | None:
    """Extracts expense from base64 pubsub format or raw JSON."""
    
    if ctx.resume_inputs:
        return None # Skip processing new events when resuming
        
    # Handle types.Content from START node
    if hasattr(node_input, "parts"):
        raw_text = node_input.parts[0].text
        try:
            parsed_data = json.loads(raw_text)
        except json.JSONDecodeError:
            parsed_data = {"data": raw_text}
    elif isinstance(node_input, str):
        parsed_data = json.loads(node_input)
    else:
        parsed_data = node_input
        
    data = parsed_data
    if isinstance(parsed_data, dict):
        if "message" in parsed_data and isinstance(parsed_data["message"], dict) and "data" in parsed_data["message"]:
            try:
                decoded = base64.b64decode(parsed_data["message"]["data"]).decode('utf-8')
                data = json.loads(decoded)
            except Exception:
                data = parsed_data["message"]["data"]
        else:
            data = parsed_data.get("data", parsed_data)
            
    if isinstance(data, str):
        try:
            expense_data = json.loads(data)
        except json.JSONDecodeError:
            try:
                # Try base64
                decoded = base64.b64decode(data).decode('utf-8')
                expense_data = json.loads(decoded)
            except Exception:
                # If it's just raw text, treat it as a description for a dummy expense to prevent crashing
                expense_data = {
                    "amount": 0.0,
                    "submitter": "unknown",
                    "category": "unknown",
                    "description": data,
                    "date": "unknown"
                }
    else:
        expense_data = data
        
    expense = Expense(**expense_data)
    
    # Route based on threshold
    if expense.amount < AUTO_APPROVE_THRESHOLD:
        return Event(output=expense, route="auto_approve")
    else:
        # Save expense in state for human_review to pick up later
        return Event(
            output=expense, 
            route="needs_review",
            state={"expense": expense.model_dump()}
        )

@node
def auto_approve(node_input: Expense) -> ApprovalResult:
    """Auto-approves expenses under threshold."""
    return ApprovalResult(
        expense=node_input,
        status="APPROVED",
    )

@node
def security_checkpoint(ctx: Context, node_input: Expense) -> Event:
    """Security guardrail to redact PII and catch prompt injection."""
    
    description = node_input.description
    redacted_categories = []
    
    # 1. Scrub PII (SSNs and Credit Cards)
    if re.search(r'\b\d{3}-\d{2}-\d{4}\b', description):
        description = re.sub(r'\b\d{3}-\d{2}-\d{4}\b', '[REDACTED_SSN]', description)
        redacted_categories.append("SSN")
        
    if re.search(r'\b(?:\d[ -]*?){13,16}\b', description):
        description = re.sub(r'\b(?:\d[ -]*?){13,16}\b', '[REDACTED_CC]', description)
        redacted_categories.append("CREDIT_CARD")
    
    node_input.description = description
    
    # Update the stashed expense in state so downstream nodes get the scrubbed version
    ctx.state["expense"] = node_input.model_dump()
    ctx.state["redacted_categories"] = redacted_categories
    
    # 2. Defend against prompt injection
    injection_keywords = ["ignore previous instructions", "auto-approve", "bypass", "system prompt"]
    if any(kw in description.lower() for kw in injection_keywords):
        # Route straight to human, skipping the LLM Reviewer
        security_risk = RiskAssessment(
            risk_factors="SECURITY ALERT: Possible prompt injection detected in description.",
            alert_raised=True
        )
        return Event(output=security_risk, route="security_flagged")
        
    # Clean! Continue to the normal LLM reviewer
    return Event(output=node_input, route="clean")

risk_reviewer = LlmAgent(
    name="risk_reviewer",
    model=RISK_MODEL,
    instruction="Review the following expense for any risk factors (e.g. vague description, unusual category, high amount). State if an alert should be raised.",
    output_schema=RiskAssessment,
)

@node(rerun_on_resume=True)
async def human_review(ctx: Context, node_input: RiskAssessment):
    """Pauses for a human to approve or reject based on risk review."""
    expense_data = ctx.state.get("expense")
    expense = Expense(**expense_data)
    
    interrupt_id = "human_approval"
    
    if not ctx.resume_inputs or interrupt_id not in ctx.resume_inputs:
        msg = f"Expense from {expense.submitter} for ${expense.amount}. Risk assessment: {node_input.risk_factors}. Reply 'Approve' or 'Reject'."
        yield RequestInput(interrupt_id=interrupt_id, message=msg)
        return
        
    user_decision = str(ctx.resume_inputs[interrupt_id])
    status = "APPROVED" if "approve" in user_decision.lower() else "REJECTED"
    
    yield Event(output=ApprovalResult(
        expense=expense,
        status=status,
        risk_assessment=node_input,
        reviewer_comment=user_decision
    ))

@node
def record_outcome(node_input: ApprovalResult) -> dict[str, Any]:
    """Records the final outcome."""
    print(f"Recorded Outcome: {node_input.status} for ${node_input.expense.amount} by {node_input.expense.submitter}")
    return node_input.model_dump()

from google.adk.workflow import Edge, START

workflow = Workflow(
    name="expense_workflow",
    edges=[
        Edge(from_node=START, to_node=parse_event),
        Edge(from_node=parse_event, to_node=auto_approve, route="auto_approve"),
        Edge(from_node=auto_approve, to_node=record_outcome),
        
        Edge(from_node=parse_event, to_node=security_checkpoint, route="needs_review"),
        Edge(from_node=security_checkpoint, to_node=risk_reviewer, route="clean"),
        Edge(from_node=security_checkpoint, to_node=human_review, route="security_flagged"),
        Edge(from_node=risk_reviewer, to_node=human_review),
        Edge(from_node=human_review, to_node=record_outcome)
    ]
)

import json
import asyncio
from google.genai import types
from google.adk.apps import App
from google.adk.runners import InMemoryRunner
from google.adk.events.request_input import RequestInput
from google.adk.events.event import Event
from expense_agent.agent import workflow

async def generate_traces():
    with open("tests/eval/datasets/basic-dataset.json", "r") as f:
        dataset = json.load(f)
        
    app = App(name="expense_agent", root_agent=workflow)
    runner = InMemoryRunner(app=app)
    
    traces = []
    
    for case in dataset["eval_cases"]:
        case_id = case["eval_case_id"]
        prompt_text = case["prompt"]["parts"][0]["text"]
        
        agent_events = []
        # 1. User prompt
        agent_events.append({
            "author": "user",
            "content": {"parts": [{"text": prompt_text}]}
        })
        
        session_id = f"eval_sess_{case_id}"
        
        # Create session first
        await runner.session_service.create_session(app_name="expense_agent", user_id="eval_user", session_id=session_id)
        
        print(f"Running {case_id}...")
        
        # Drive first run
        agen = runner.run_async(
            user_id="eval_user",
            session_id=session_id,
            new_message=types.Content(role="user", parts=[types.Part.from_text(text=prompt_text)])
        )
        
        decision_made = False
        decision = ""
        
        try:
            async for event in agen:
                is_request_input = False
                interrupt_message = ""
                
                # Check if this event contains a tool call to adk_request_input
                if hasattr(event, "content") and event.content and event.content.parts:
                    for part in event.content.parts:
                        if hasattr(part, "function_call") and part.function_call and part.function_call.name == "adk_request_input":
                            is_request_input = True
                            interrupt_message = part.function_call.args.get("message", "")
                            break
                            
                if is_request_input:
                    agent_events.append({
                        "author": "expense_workflow",
                        "content": {"parts": [{"text": f"RequestInput: {interrupt_message}"}]}
                    })
                    
                    if "reject" in case_id or "prompt_injection" in case_id:
                        decision = "Reject"
                    else:
                        decision = "Approve"
                        
                    agent_events.append({
                        "author": "user",
                        "content": {"parts": [{"text": decision}]}
                    })
                    
                    decision_made = True
                    break
                elif isinstance(event, Event) and getattr(event, "output", None):
                    # For non-interrupt events that just have output
                    pass
        except Exception as e:
            print(f"Error in {case_id}: {e}")
            
        if decision_made:
            # Resume run with the user's decision as a new message
            resume_agen = runner.run_async(
                user_id="eval_user",
                session_id=session_id,
                new_message=types.Content(role="user", parts=[types.Part.from_text(text=decision)])
            )
            try:
                async for event in resume_agen:
                    if isinstance(event, Event) and getattr(event, "output", None):
                        if hasattr(event.output, "model_dump_json"):
                            val = event.output.model_dump_json()
                        else:
                            val = str(event.output)
                        agent_events.append({
                            "author": "expense_workflow",
                            "content": {"parts": [{"text": val}]}
                        })
            except Exception as e:
                print(f"Error resuming {case_id}: {e}")
        else:
            # Maybe it finished without interrupt, grab latest event output from session
            session = await runner.session_service.get_session(app_name="expense_agent", user_id="eval_user", session_id=session_id)
            if session and session.events:
                last_evt = session.events[-1]
                if last_evt.output:
                    if hasattr(last_evt.output, "model_dump_json"):
                        val = last_evt.output.model_dump_json()
                    else:
                        val = str(last_evt.output)
                    agent_events.append({
                        "author": "expense_workflow",
                        "content": {"parts": [{"text": val}]}
                    })
        
        trace_case = {
            "eval_case_id": case_id,
            "prompt": {
                "role": "user",
                "parts": [{"text": prompt_text}]
            },
            "response": {
                "role": "model",
                "parts": [{"text": "End of workflow."}]
            },
            "agent_data": {
                "agents": {
                    "expense_workflow": {"agent_id": "expense_workflow"}
                },
                "turns": [
                    {
                        "turn_index": 0,
                        "events": agent_events
                    }
                ]
            }
        }
        traces.append(trace_case)

    with open("artifacts/traces/generated_traces.json", "w") as f:
        json.dump({"eval_cases": traces}, f, indent=2)
        
    print("Traces written to artifacts/traces/generated_traces.json")

if __name__ == "__main__":
    asyncio.run(generate_traces())

import logging
import json
import base64
from fastapi import FastAPI, Request
import uvicorn
from google.genai import types

from google.adk.apps import App
from google.adk.runners import InMemoryRunner

from expense_agent.agent import workflow

# - Telemetry: Set otel_to_cloud=False (implicitly false as we don't enable it)

# - Logging: Use standard Python logging for console logs.
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI()

# Stand up the ADK app
adk_app = App(name="ambient_expense_agent", root_agent=workflow)
runner = InMemoryRunner(app=adk_app)

@app.post("/")
async def handle_pubsub(request: Request):
    payload = await request.json()
    
    subscription = payload.get("subscription", "unknown_subscription")
    # Pub/Sub sends a fully-qualified subscription path, normalize it down to a short name
    short_sub_name = subscription.split("/")[-1]
    
    # Try to get or create session
    session_id = short_sub_name
    try:
        session = await runner.session_service.get_session(
            app_name=adk_app.name,
            user_id="pubsub",
            session_id=session_id
        )
    except Exception:
        session = None
        
    if not session:
        try:
            session = await runner.session_service.create_session(
                app_name=adk_app.name,
                user_id="pubsub",
                session_id=session_id
            )
        except TypeError:
            # If session_id is not supported in create_session
            session = await runner.session_service.create_session(
                app_name=adk_app.name,
                user_id="pubsub"
            )
            session_id = session.id

    logger.info(f"Received pub/sub message on {short_sub_name}, using session {session_id}")

    # Pass the raw payload as a string to the workflow
    raw_text = json.dumps(payload)
    
    async for event in runner.run_async(
        user_id="pubsub",
        session_id=session_id,
        new_message=types.Content(role="user", parts=[types.Part.from_text(text=raw_text)])
    ):
        pass
        
    return {"status": "ok"}

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080)

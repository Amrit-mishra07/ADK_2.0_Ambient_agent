import asyncio
from google.adk.apps import App
from google.adk.runners import InMemoryRunner
from google.genai import types

from expense_agent.agent import workflow

async def main():
    app = App(name="test_app", root_agent=workflow)
    runner = InMemoryRunner(app=app)
    
    session = await runner.session_service.create_session(
        app_name="test_app", user_id="test_user"
    )
    
    print("--- FIRST RUN ---")
    payload = '{"data": {"amount": 150.0, "submitter": "alice@company.com", "category": "software", "description": "IDE License", "date": "2026-06-06"}}'
    
    async for event in runner.run_async(
        user_id="test_user",
        session_id=session.id,
        new_message=types.Content(role="user", parts=[types.Part.from_text(text=payload)]),
    ):
        if getattr(event, "message", None):
            print("Message:", event.message.parts[0].text if getattr(event.message, "parts", None) else event.message)
            
    print("--- RESUME ---")
    try:
        async for event in runner.run_async(
            user_id="test_user",
            session_id=session.id,
            new_message=types.Content(role="user", parts=[types.Part.from_text(text="Approve")]),
            resume_inputs={"human_approval": "Approve"}
        ):
            if getattr(event, "message", None):
                print("Message:", event.message.parts[0].text if getattr(event.message, "parts", None) else event.message)
            else:
                print("Event:", event)
    except Exception as e:
        import traceback
        traceback.print_exc()
            
    print("DONE")

if __name__ == "__main__":
    asyncio.run(main())

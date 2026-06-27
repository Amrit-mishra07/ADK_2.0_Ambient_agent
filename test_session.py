import asyncio
from google.adk.apps import App
from google.adk.runners import InMemoryRunner
from expense_agent.agent import workflow

async def main():
    app = App(name="expense_agent", root_agent=workflow)
    runner = InMemoryRunner(app=app)
    
    session = await runner.session_service.create_session(app_name="expense_agent", user_id="user", session_id="test_sess")
    print(dir(session))
    print(getattr(session, "agent_data", None))
    print(getattr(session, "trace", None))
    
asyncio.run(main())

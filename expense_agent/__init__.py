from google.adk.apps import App
from .agent import workflow

app = App(
    name="expense_agent",
    root_agent=workflow,
)

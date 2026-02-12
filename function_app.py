"""
Azure Functions app entry point (v2 programming model).

Registers all function blueprints.
"""

import azure.functions as func

from functions.manage_subscription import bp as subscription_bp
from functions.process_email import bp as process_email_bp
from functions.feedback_loop import bp as feedback_loop_bp

app = func.FunctionApp()

app.register_functions(subscription_bp)
app.register_functions(process_email_bp)
app.register_functions(feedback_loop_bp)

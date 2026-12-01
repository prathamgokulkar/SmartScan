
import os

env_path = 'backend/.env'

# Content to append
langsmith_config = """
# LangSmith Configuration
LANGSMITH_TRACING=true
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
LANGSMITH_API_KEY=
LANGSMITH_PROJECT=smartscan
"""

try:
    with open(env_path, 'r') as f:
        content = f.read()
    
    if "LANGSMITH_TRACING" not in content and "LANGCHAIN_TRACING_V2" not in content:
        with open(env_path, 'a') as f:
            f.write(langsmith_config)
        print("Success: Appended LangSmith config to .env")
    else:
        print("Info: LangSmith config already present in .env")
        
except Exception as e:
    print(f"Error: {e}")

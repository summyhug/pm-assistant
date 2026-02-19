import os
from dotenv import load_dotenv
from langchain_ollama import ChatOllama

# Load environment variables
load_dotenv()

# Setup the LLM
# You can switch models here easily
LLM_MODEL = "qwen2.5:7b"
TEMPERATURE = 0.3

llm = ChatOllama(model=LLM_MODEL, temperature=TEMPERATURE)

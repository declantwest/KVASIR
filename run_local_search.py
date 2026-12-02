"""Entry point for the singleton local memory search service."""
import sys
sys.dont_write_bytecode = True
from ai_data_memory.local_search import main

if __name__ == '__main__':
    main()

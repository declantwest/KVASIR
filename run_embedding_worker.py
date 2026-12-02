"""Project-confined automatic embedding worker entrypoint."""
import sys
sys.dont_write_bytecode = True

if __name__ == '__main__':
    from ai_data_memory.embedding_worker import main
    main()

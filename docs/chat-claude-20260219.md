I have used vanna.ai for my Data Copilot RAG app, which an easy-to-use framework at https://github.com/vanna-ai/vanna ,  it is cloned locally at ~/projects/wgong/vanna

I like its big collection of relational and vector DB adapters, 
but we could do better than its code structure by creating 2 abstraction layers
- dd-db at /home/papagame/projects/digital-duck/dd-db
- dd-vectordb at /home/papagame/projects/digital-duck/dd-vectordb

Since Vanna is MIT-licensed, we can build on it by creating `dd-db` and `dd-vectordb` pip-installable packages, it is mostly a refactoring task, but you can handle them. 

Make sure 
- each repo/pkg will have cookbook examples, one can use them for testing and learning
- please document any design choice along the way in DESIGN.md inside sub-folder "docs"

Good luck!



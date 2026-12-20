# djpipe client

React + TypeScript + Vite app for browsing, playing and tagging the djpipe library.
It talks only to the library API (`djpipe serve`, FastAPI, port 8765).

How to run and test it: [docs/RUNBOOK.md](../docs/RUNBOOK.md).

```
src/
  api/schema.d.ts   generated from the FastAPI models — never edit, run `npm run gen:api`
  api/client.ts     typed fetch wrapper
  components/       Sidebar (views, tags, source-folder tree), TrackTable (virtualised),
                    DetailPanel (tags, fields, origin, activity), Player, Timeline, Stars
  lib/              formatting, folder tree
```

# Frontend

React 19 with Vite, Tailwind v3, shadcn/ui, TipTap for templates and Vitest.
Setup and running are in the [root README](../README.md).

```sh
npm run dev        # http://localhost:5173, forwards API requests to the backend
npm run build      # writes dist/, which the backend can serve (STATIC_DIR)
npm run preview    # serves dist/ at http://localhost:4173
npm run lint
npm run knip       # unused files, exports and packages
npm run test:run   # or `npm test` to watch
```

No env file is needed: see [.env.example](.env.example) for the two optional
variables.

## Conventions

- Writes go through `useAction` (`src/lib/useAction.js`): loading, success and
  error toasts, and a pending flag for the button.
- Requests go through `src/lib/apiClient.js` (session cookie, error shape,
  slow-start banner); endpoint helpers are in `src/lib/api.js`.
- shadcn primitives are in `src/components/ui/`, imported through `@/`.

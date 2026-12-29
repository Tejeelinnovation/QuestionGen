# Frontend — Question Generation System

React 19 + TypeScript 6 + Vite 8 + Tailwind CSS v4 single-page application for the Question Generation System platform.

---

## Tech Stack

- **UI**: React `19.2.8`, TypeScript `~6.0.2`, Tailwind CSS `4.3.3` (`@tailwindcss/vite`), `lucide-react` icons, `radix-ui` / shadcn (`radix-nova`) primitives
- **Routing & HTTP**: `react-router-dom 7.18.3`, Axios `1.20.0` (JWT Bearer + automatic 401 refresh queue)
- **Math & Academic Rendering**: `katex 0.19.0` + `katex/dist/contrib/mhchem` (`\ce{...}`), custom SMILES chemical structure, cladogram, and geography map-work components
- **Build & Lint**: Vite `8.2.2`, `oxlint 1.79.0` (config in `.oxlintrc.json`)

---

## Local Development

### Prerequisites
- Node.js 18+ and npm
- Running Django backend (default `http://127.0.0.1:8000`)

### Commands

```bash
cd frontend
npm install          # Install dependencies
npm run dev          # Start Vite dev server on http://localhost:5173
npm run build        # Type-check (tsc -b) and build production bundle
npm run lint         # Run oxlint
npm run preview      # Preview production build locally
```

### Environment Variables

Create `frontend/.env` (optional for local dev):

```env
VITE_API_BASE_URL=http://127.0.0.1:8000
```

During local dev, `vite.config.ts` proxies `/api` and `/media` to `http://127.0.0.1:8000`. Manual Rollup chunks split `vendor-katex`, `vendor-icons`, and `vendor-react`.

> **Serverless email helper**: `frontend/api/send-email.js` reads `EMAIL_HOST_USER` and `EMAIL_HOST_PASSWORD` from the Vercel environment. Do not rely on fallback defaults in source — ensure both env vars are configured in Vercel.

---

## Source Layout (`frontend/src/`)

```text
src/
├── api/           # 17 domain API modules + client.ts (Axios instance, sessionStorage tokens)
├── auth/          # AuthContext.tsx, RequireCapability.tsx
├── context/       # NotificationContext.tsx (30s polling, hidden for Super Admin), ToastContext.tsx
├── constants/     # educationData.ts, features.ts (SHOW_SLM_BENCHMARKS_UI), proficiencyTiers.ts
├── hooks/         # 16 hooks (useBreakpoint, useExamCountdown, useExamProctoring, useOfflineExamSync, etc.)
├── layouts/       # AppLayout + DesktopLayout (top navbar), TabletLayout (top bar + drawer), MobileLayout (bottom bar)
├── lib/           # motion.ts, utils.ts, groupDeliveries.ts
├── components/    # 79 components across 13 folders (ui/ has 27 incl. MathText, custom-select, ChemicalStructure)
├── pages/         # 116 lazy-loaded page files incl. pages/mobile/ and pages/tablet/ counterparts
├── types/         # index.ts (16 CapabilityName values), katex-mhchem.d.ts
├── utils/         # latexSanitizer, academicText, examSections, paperSectionUtils, userPermissions, etc.
├── routes.tsx     # Lazy-loaded capability-guarded route definitions
└── index.css      # Tailwind v4 @theme tokens, utility classes, print stylesheet
```

---

## Key Conventions

- **Auth storage**: JWT tokens are stored in `sessionStorage` (`access_token`, `refresh_token`), never `localStorage`.
- **Capability gating**: Always guard routes and controls with `hasCapability()` / `<RequireCapability>`, never `role_label`.
- **Responsive design**: Every major screen ships Desktop, Tablet, and Mobile views selected via `useBreakpoint()`.
- **Math & rich text**: Render academic content through `<MathText />` (`src/components/ui/MathText.tsx`) for KaTeX, `mhchem`, tables, Match-the-Following, RTL (`dir="auto"`), SMILES, cladograms, and map work.
- **Design tokens & motion**: See [`../DESIGN_SYSTEM.md`](../DESIGN_SYSTEM.md) for color/font/radius tokens, UX patterns, and known drift notes.

---

## Deployment (Vercel)

Configured in `frontend/vercel.json`:
- **Root Directory**: `frontend`
- **Framework**: Vite
- **Build Command**: `npm run build`
- **Required Env Var**: `VITE_API_BASE_URL` (production Django backend URL)
- HTML responses use `max-age=0, must-revalidate`; `/assets/*` uses immutable caching; non-`/api/` paths rewrite to `/index.html`.

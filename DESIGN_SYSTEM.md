# Design System Reference
**Question Generation System — Frontend UI**

> Authoritative tokens live in `frontend/src/index.css` as Tailwind v4 `@theme` variables.
> Prefer named token classes over raw hex values, and see [Known Drift](#known-drift--audit-notes)
> below for areas where existing code diverges from this specification.

---

## Design Tokens (`frontend/src/index.css`)

### Color Palette

| Token Name | Class | Hex | Usage |
|---|---|---|---|
| `--color-bg` | `bg-bg` | `#F7F5F1` | Page background — warm off-white |
| `--color-ink` | `text-ink` | `#111111` | Body text — near-black |
| `--color-forest` | `bg-forest` / `text-forest` | `#1F4D3A` | Primary accent — deep forest green |
| `--color-ember` | `bg-ember` / `text-ember` | `#E8632C` | Secondary accent — burnt orange |
| `--color-lime` | `bg-lime` / `text-lime` | `#D4F547` | Tertiary accent — electric lime (sparingly) |
| `--color-grape` | `bg-grape` / `text-grape` | `#8B7BC7` | Muted accent — dusty purple (tags/pills) |
| `--color-surface` | `bg-surface` | `#FFFFFF` | Card surfaces |
| `--color-surface-muted` | `bg-surface-muted` | `#F0EDE8` | Subtle muted surface |
| `--color-border` | `border-border` | `#E2DDD7` | Warm subtle border |
| `--color-border-strong` | `border-border-strong` | `#C8C2BB` | Emphasized border |

Pill utility variants in `index.css`: `.pill`, `.pill-forest`, `.pill-ember`, `.pill-grape`, `.pill-lime`, `.pill-muted`, `.pill-teal` (`#0F766E`).

### Typography

| Token | Value | Loaded in `index.html`? | Used for |
|---|---|---|---|
| `--font-heading` | `"Space Grotesk", system-ui, sans-serif` | Yes (400;500;600;700) | h1–h6, hero text, card titles |
| `--font-body` | `"Inter", system-ui, sans-serif` | Yes (400;500;600) | Body copy, labels, inputs |
| `--font-mono` | `"JetBrains Mono", "Fira Code", monospace` | **No** (system monospace fallback) | Code blocks, IDs |

### Border Radius, Spacing & Shadows

| Category | Token | Value | Use on |
|---|---|---|---|
| Radius | `--radius-sm` | `6px` | Small badges, tooltips |
| Radius | `--radius-card` | `12px` | Card components |
| Radius | `--radius-lg` | `16px` | Large panels, modals |
| Radius | `--radius-pill` | `9999px` | Buttons, filter pills, tags |
| Spacing | `--spacing-18` / `22` / `26` | `4.5rem` / `5.5rem` / `6.5rem` | Layout spacing extensions |
| Shadow | `--shadow-card` / `--shadow-float` / `--shadow-none` | CSS tokens | Card, floating surface, flat states |

Also included in `index.css`: `.skeleton-shimmer`, `.progress-active-stripe`, hero animation keyframes, and a full `@media print` A4 stylesheet. **Dark mode is not implemented.**

---

## Responsive Layout Architecture

### Hook: `useBreakpoint()` (`frontend/src/hooks/useBreakpoint.ts`)
Returns `'mobile' | 'tablet' | 'desktop'` via `ResizeObserver` on `document.documentElement` + window resize events.

| Breakpoint | Width | Actual Layout Component |
|---|---|---|
| `mobile` | `<= 767px` | `layouts/mobile/MobileLayout.tsx` — bottom tab bar, single-column flow |
| `tablet` | `768–1024px` | `layouts/tablet/TabletLayout.tsx` — sticky top bar + slide-out navigation drawer |
| `desktop` | `> 1024px` | `layouts/desktop/DesktopLayout.tsx` — **sticky top horizontal navbar** (no sidebar) |

`layouts/AppLayout.tsx` selects the active layout shell and wraps lazy-loaded pages (which have responsive counterparts under `src/pages/mobile/` and `src/pages/tablet/`).

---

## Component Inventory (`frontend/src/components/`, 79 files)

### UI Primitives (`src/components/ui/`, 27 files)
- **shadcn/ui (`radix-nova` preset)**: `badge`, `button`, `card`, `dialog`, `dropdown-menu`, `input`, `select`, `table`, `tabs`
- **Layout & Motion**: `animated-card`, `bento-grid`, `pagination`, `skeleton`, `RouteErrorBoundary`, `ConfirmDeleteModal`
- **Form Controls**: `custom-select` (auto-search when `options.length > 7`, auto-flip upward when `<220px` below, keyboard/touch support, optional badge), `searchable-select`, `searchable-subject-select`, `phone-input`, `ScheduleDateTimePicker`
- **Academic & Rich Rendering**: `MathText` (KaTeX + `mhchem`, markdown tables, Match-the-Following, fenced blocks, RTL `dir="auto"`), `MathToolbar`, `ChemicalStructure` (SMILES), `CladogramTree` (taxonomy trees), `GeographyMapWork` (maps), `VisualDiagramCard`, `JobDurationTimer`

### Domain Component Folders
| Folder | Count | Key Components |
|---|---:|---|
| `ai-quota/` | 7 | Super Admin Gemini/Groq usage & cooldown controls |
| `attempts/` | 8 | Exam sitting, `ConfirmSubmitModal`, grading & result controls |
| `audit/` | 1 | `SuperAdminAuditLogViewer` |
| `dashboards/` | 1 | `DemoAccountsCard` |
| `landing/` | 7 | Login / landing visual components |
| `notifications/` | 1 | `NotificationBell` (desktop popover, tablet drawer, mobile sheet) |
| `papers/` | 4 | Printable sheet, question replacement, paper controls |
| `profile/` | 2 | `EditProfileModal`, `ChangePasswordModal` |
| `qbm/` | 5 | `DEOSubmissionsView`, `ValidatorQueueView`, `ValidatorReviewModal`, `ValidationHistoryDrawer`, `ValidationStatusBadge` |
| `schools/` | 6 | `BulkImportModal`, `ClassManagementView`, `CreateSchoolDrawer`, `EditSchoolModal`, policy controls |
| `teachers/` | 2 | `TeacherClassesSection` and teacher helpers |
| `users/` | 8 | `CreateUserDrawer`, `UpdateUserModal`, `PermissionManager`, user controls |

### Key Hooks (`frontend/src/hooks/`, 16 files)
- **Layout & Exam**: `useBreakpoint`, `useExamCountdown`, `useExamProctoring`, `useExamNavigationState`, `useOfflineExamSync`, `useStudentResultSections`, `useTeacherGradingNavigation`
- **Jobs & Progress**: `useAsyncPaperGeneration`, `useAsyncPdfInspection`, `useLiveProgressTiming`, `usePackExportJob`
- **Domain Controllers**: `useBatchResults`, `usePaperLanguageReport`, `useQBMDashboard`, `useTeacherMyClass`, `useTieredDeliveryController`

### Utilities (`src/lib/` & `src/utils/`)
- `src/lib/motion.ts` — single source of truth for motion tokens, physics, and stagger utilities
- `src/lib/utils.ts` — `cn()` helper (`clsx` + `tailwind-merge`)
- `src/lib/groupDeliveries.ts` — delivery batch grouping
- `src/utils/latexSanitizer.ts`, `academicText.ts`, `examSections.ts`, `paperSectionUtils.ts`, `versionSectionUtils.ts`, `versionLabelUtils.ts`, `dateUtils.ts`, `errorUtils.ts`, `studentSort.ts`, `userPermissions.ts`

---

## Motion & Animation System

Centralized in `frontend/src/lib/motion.ts` and `frontend/src/index.css`:

| Token | Desktop / Tablet | Mobile (Touch) | Purpose |
|---|---|---|---|
| Stagger Delay | `60ms` per item | `40ms` per item | Sequential list/grid entrance |
| Entrance Duration | `300ms` | `200ms` | Card & section entrance (`--duration-enter*`) |
| Entrance Easing | `cubic-bezier(0.16, 1, 0.3, 1)` | `ease-out` | Decelerating arrival |
| Entrance Transform | `translateY(12px) → 0` | `translateY(6px) → 0` | Vertical displacement |
| Hover-Lift | `-translate-y-1`, `hover:shadow-md`, `200ms ease-out` | N/A | Interactive card elevation |
| Press Feedback | `active:scale-[0.99]` (card) / `active:scale-95` (button), `100ms ease-out` | Same | Tactile press |

**Non-animated scope**: action buttons (press only), form inputs (instant color/ring transition), and `TestAttemptPage` (minimal motion to prevent cognitive fatigue during exams).

---

## Core UX Patterns

### 1. User Management & Permissions (`CreateUserDrawer`, `UpdateUserModal`, `PermissionManager`)
- Slide-in drawer/sheet on desktop, elevated modal on tablet, full-screen overlay on mobile.
- Edit actions gated by `canEditUser(currentUser, targetUser)`.
- `PermissionManager` is visible only to `CREATE_SCHOOL_ADMIN` holders and triggers instant `POST /api/users/{id}/permissions/` / `DELETE /api/users/{id}/permissions/{cap}/` toggles with rollback on error.

### 2. Notifications & Toasts
- **Toast System (`src/context/ToastContext.tsx`)**: `useToast()` exposes `showToast`, `success`, `error`, `info`, `warning`, `removeToast` (default `4500ms`, top-center stack).
- **Notification Center (`src/context/NotificationContext.tsx`, `NotificationBell.tsx`)**: **disabled/hidden for Super Admin**. Polls unread count every `30s` and on window focus, supports `all`/`unread` tabs, mark-read/mark-all-read, and route-based auto-read (`/tier-requests`, `/my-levels`, `/attempts/:id/(grade|result)`, `/deliveries/:id/(attempt|results)`, `/qbm/*`, `/pyq-insights`).

### 3. Academic & Multilingual Math Rendering (`MathText.tsx`)
- Powered by **KaTeX + `mhchem`** (`\ce{...}`) — no MathJax in the browser.
- Supports `$..$`, `$$..$$`, `\(..\)`, `\[..\]`, un-delimited LaTeX repair, markdown pipe tables, 2-column Match-the-Following tables, fenced code blocks (`smiles`/`chemical` → `ChemicalStructure`, `cladogram`/`taxonomy`/`tree` → `CladogramTree`, `mapwork`/`map` → `GeographyMapWork`), inline code, `**bold**`, and `dir="auto"` RTL.

### 4. Profile Page (`/profile`)
- Single profile entry point across desktop navbar, tablet header/drawer, and mobile bottom tab bar.
- Displays identity, school branch, creator provenance, read-only capability matrix, password change, and sign-out confirmation.

---

## Design Guidelines

**Avoid**: purple/blue decorative gradients, emoji as UI icons, unnecessary glassmorphism on cards, uniform border-radius everywhere, identical heavy drop shadows on every card.

**Prefer**: asymmetric bento layouts, flat functional accent blocking, strong heading typography (`Space Grotesk`), purposeful motion from `src/lib/motion.ts`, `lucide-react` outline icons, and warm `#F7F5F1` canvas background.

---

## Known Drift / Audit Notes

These verified mismatches currently exist in `frontend/src/` and are worth tracking during future cleanup:

1. **shadcn base components**: All 9 base primitives in `src/components/ui/` still reference undefined template vars (`bg-primary`, `bg-muted`, `text-muted-foreground`, `bg-destructive`, `border-ring`, `bg-background`, `text-foreground`); `badge.tsx` uses `rounded-4xl`.
2. **Custom cards**: `bento-grid.tsx` and `animated-card.tsx` hardcode `rounded-xl`, `bg-white`, `border-ink/10`.
3. **Raw hex & palette leaks**: 14 files contain raw hex values (incl. `ToastContext.tsx` and `.progress-active-stripe`), and 63 files use default Tailwind palette classes (`gray`/`slate`/`zinc`/`emerald`/`indigo`/`purple`/`blue`/`amber`/`teal`).
4. **Backdrop blur & gradients**: 53 files use `backdrop-blur` (incl. layouts and `ToastContext.tsx`), and 2 files use gradient classes.
5. **Icon leak**: `TabletLayout.tsx` renders Unicode `☰` instead of a Lucide icon for the menu button.
6. **Leftover `dark:` classes**: 18 `dark:` class occurrences remain across 11 files even though dark mode is not implemented.
7. **Font loading**: `index.html` loads `Space Grotesk` and `Inter` only; `JetBrains Mono` / `Fira Code` are not loaded.
8. **`PermissionManager` capability coverage**: `src/types/index.ts` defines **16** capabilities, while `PermissionManager.tsx` currently displays **13** across 3 categories (`Administration`, `Curriculum & Papers`, `Examination & Results`), omitting `INGEST_GLOBAL_QUESTIONS`, `VIEW_PYQ_INSIGHTS`, and `MANAGE_PYQ_PAPERS`.
9. **Legacy dev badge CSS**: `.breakpoint-badge` rules remain in `index.css` despite being retired from the UI.

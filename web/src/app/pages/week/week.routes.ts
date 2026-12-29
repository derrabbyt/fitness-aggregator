import { Routes } from '@angular/router';

/** The Week tab (?day=YYYY-MM-DD for the check-in week holding it; default: see week-page.ts). */
export const WEEK_ROUTES: Routes = [
  { path: '', title: 'Check-in · Coach', loadComponent: () => import('./week-page').then((m) => m.WeekPage) },
];

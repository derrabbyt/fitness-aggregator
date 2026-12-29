import { Routes } from '@angular/router';

/** The Setup tab: one page. */
export const SETUP_ROUTES: Routes = [
  { path: '', title: 'Setup · Coach', loadComponent: () => import('./setup-page').then((m) => m.SetupPage) },
];

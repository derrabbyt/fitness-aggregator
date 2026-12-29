import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Icon } from '../../ui/icon';
import { HomeView } from './home.types';

/**
 * Home's banner: only on today, and only while something is open. Each open
 * alert (a sync failing or stale, the model failing) on its own line; each
 * open proposal links to the Week page (decided in Telegram).
 */
@Component({
  selector: 'app-home-banner',
  imports: [RouterLink, Icon],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (banner(); as b) {
      <div class="banners" role="status">
        @for (a of b.alerts; track a.key) {
          <div class="banner alert">
            <app-icon name="alert" />
            <span class="text">{{ a.text }}</span>
          </div>
        }
        @for (p of b.proposals; track p.id) {
          <a class="banner tap" routerLink="/week">
            <app-icon name="alert" />
            <span class="text"><span class="m">Proposal waiting:</span> {{ p.text }}
              <span class="t2">Decide in Telegram.</span></span>
            <app-icon name="right" class="chev" />
          </a>
        }
      </div>
    }
  `,
  styles: `
    .banners { display: grid; gap: 8px; margin-bottom: 12px; }
    .banner { display: flex; align-items: center; gap: 10px; padding: 12px 14px; border-radius: var(--radius);
      background: var(--banner-bg); box-shadow: 0 0 0 1px var(--banner-ring); --icon: 18px; }
    .banner > app-icon:first-child { color: var(--info); }
    .alert > app-icon:first-child { color: var(--warning); }
    .text { flex: 1; min-width: 0; }
    .chev { --icon: 16px; color: var(--text-3); }
    .tap { cursor: pointer; }
    @media (min-width: 900px) { .banners { margin-bottom: 16px; } }
  `,
})
export class HomeBannerComponent {
  readonly view = input.required<HomeView>();
  protected readonly banner = computed(() => (this.view().is_today ? (this.view().banner ?? null) : null));
}

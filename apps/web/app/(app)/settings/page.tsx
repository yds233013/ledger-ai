'use client';

import { useQuery } from '@tanstack/react-query';

import { ConsentCard } from '@/components/settings/consent-card';
import { DangerZone } from '@/components/settings/danger-zone';
import { ExportCard } from '@/components/settings/export-card';
import { UsageCard } from '@/components/settings/usage-card';
import { AiBadge, Badge, Card, CardHeader, ErrorState, Skeleton } from '@/components/ui/primitives';
import { api } from '@/lib/api-client';
import { queryKeys } from '@/lib/query-keys';

/**
 * When a demo account ends, in words rather than a raw timestamp.
 *
 * "in about 6 hours" is what someone actually needs to decide whether to keep
 * exploring; the absolute time is kept alongside it for anyone who wants it.
 */
function formatExpiry(iso: string): string {
  const remainingMs = new Date(iso).getTime() - Date.now();
  if (remainingMs <= 0) return 'Expired — this account is scheduled for deletion';

  const hours = Math.floor(remainingMs / 3_600_000);
  const minutes = Math.floor((remainingMs % 3_600_000) / 60_000);
  const relative = hours > 0 ? `in about ${hours}h ${minutes}m` : `in about ${minutes}m`;
  return `${relative} (${new Date(iso).toLocaleString()})`;
}

export default function SettingsPage() {
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: queryKeys.profile,
    queryFn: api.profile,
  });

  if (isLoading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-48" />
        <Skeleton className="h-64" />
      </div>
    );
  }

  if (isError || !data) {
    return (
      <Card>
        <ErrorState message={(error as Error)?.message ?? 'Could not load your profile.'} onRetry={() => void refetch()} />
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold tracking-tight">Settings</h1>
        <p className="mt-1 text-sm text-ink-muted">
          Your profile, what Ledger AI is actually running, and what is not built yet.
        </p>
      </header>

      <Card>
        <CardHeader title="Profile" />
        <dl className="divide-y divide-line">
          {[
            ['Email', data.email],
            ['Display name', data.display_name],
            ['Account type', data.is_demo ? 'Demo account — synthetic data only' : 'Standard'],
            // Only an ephemeral per-visitor demo has a deadline. The permanent
            // local development account is is_demo too and must not claim one.
            ...(data.is_ephemeral_demo && data.demo_expires_at
              ? ([['Expires', formatExpiry(data.demo_expires_at)]] as [string, string][])
              : []),
            ['Transactions', data.transaction_count.toLocaleString()],
            ['Accounts', data.account_count.toLocaleString()],
            ['Uploads', data.upload_count.toLocaleString()],
          ].map(([label, value]) => (
            <div key={label} className="flex items-center justify-between gap-4 px-5 py-3">
              <dt className="text-sm text-ink-muted">{label}</dt>
              <dd className="min-w-0 break-all text-right text-sm font-medium text-ink">{value}</dd>
            </div>
          ))}
        </dl>

        {data.demo_notice ? (
          <p className="border-t border-line px-5 py-3 text-xs leading-relaxed text-ink-muted">
            {data.demo_notice}
          </p>
        ) : null}
      </Card>

      <Card>
        <CardHeader
          title="AI disclosure"
          subtitle="What is producing your answers right now"
          action={<AiBadge aiEnabled={data.ai_enabled} />}
        />
        <div className="p-5">
          <p className="text-sm leading-relaxed text-ink">{data.ai_disclosure}</p>
          <ul className="mt-4 space-y-2 border-t border-line pt-4 text-xs leading-relaxed text-ink-muted">
            <li>
              <strong className="font-medium text-ink">Numbers are never model-written.</strong>{' '}
              Every figure is a SQL aggregate over your own transactions, and the explanation is
              checked against that result set before it is shown.
            </li>
            <li>
              <strong className="font-medium text-ink">Minimum data leaves the system.</strong>{' '}
              When AI is enabled, only merchant names and already-computed totals are sent — never
              raw uploaded files, account identifiers, or full statements.
            </li>
            <li>
              <strong className="font-medium text-ink">Not financial advice.</strong> Ledger AI
              reports on the data you upload and does not make recommendations.
            </li>
          </ul>
        </div>
      </Card>

      <Card>
        <CardHeader title="Features" subtitle="Honest status of every capability" />
        <ul className="divide-y divide-line">
          {data.features.map((feature) => (
            <li key={feature.key} className="flex items-start justify-between gap-4 px-5 py-3.5">
              <div className="min-w-0">
                <p className="text-sm font-medium text-ink">{feature.label}</p>
                <p className="mt-0.5 text-xs leading-relaxed text-ink-muted">{feature.note}</p>
              </div>
              <Badge tone={feature.available ? 'positive' : 'neutral'}>
                {feature.available ? 'Available' : 'Not yet'}
              </Badge>
            </li>
          ))}
        </ul>
      </Card>

      <Card>
        <CardHeader title="Connected accounts" subtitle="Future integration" />
        <div className="p-5">
          <div className="rounded-lg border border-dashed border-line bg-surface-sunken p-4">
            <Badge tone="neutral">Not implemented</Badge>
            <p className="mt-2 text-sm text-ink">
              Ledger AI does not connect to any real financial institution.
            </p>
            <p className="mt-1 text-xs leading-relaxed text-ink-muted">
              This build works only with files you upload, and every figure in the demo account is
              synthetic. A real aggregator integration would require bank-grade credential handling
              and is deliberately out of scope for this project.
            </p>
          </div>
        </div>
      </Card>

      <ConsentCard isDemo={data.is_demo} />

      <UsageCard />

      <ExportCard />

      <DangerZone />
    </div>
  );
}

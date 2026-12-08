import { ErrorBoundary } from '@/components/ErrorBoundary';
/** Private investment sourcing: direct equity, fund selection, property and buyout underwriting. */
import { WorkspaceHeader } from '@/components/layout/WorkspaceHeader';
import { PageSections } from '@/components/markets/PageSections';
import { CompanyOpportunities, FundFinder, RealEstateOpportunities } from '@/components/pe/InvestmentSourcing';
import { Workbench } from '@/components/pe/Workbench';
import { Pipeline } from '@/components/pe/Pipeline';
import { Precedents } from '@/components/pe/Comparables';
import { Performance, Waterfall } from '@/components/pe/FundTools';
import { usePeTab } from '@/components/pe/peShared.lib';
import { setPeTab } from '@/components/pe/peShared.lib';
import { PE_TABS } from '@/components/pe/peShared.lib';
import { PeGlance } from '@/components/pe/PeGlance';

// Where each tool sits in the area's workflow (Underwrite → Compare → Review), shown above its name
const STAGE: Record<string, string> = { companies: 'Source', funds: 'Select funds', 'real-estate': 'Source & develop', workbench: 'Underwrite', pipeline: 'Compare', precedents: 'Compare', waterfall: 'Review', performance: 'Review' };

export function PrivateEquityPage() {
  const tab = usePeTab();
  const t = PE_TABS.find((x) => x.id === tab) ?? PE_TABS[0];
  return (
    <div className="pe-workspace workspace-page p-4 space-y-3">
      <WorkspaceHeader area="pe" context={STAGE[t.id]} title={t.label} description={`${t.desc}.`} items={PE_TABS.map(x=>({id:x.id,label:x.label}))} onPick={id=>{const target=PE_TABS.find(x=>x.id===id);if(target)setPeTab(target.id);}}/>
      <div className="pe-tool-navigation">
        <div className="seg" role="tablist" aria-label="Private equity tools">
          {PE_TABS.map((x) => <button key={x.id} role="tab" aria-selected={tab === x.id} onClick={() => setPeTab(x.id)} className="seg-item">{x.label}</button>)}
        </div>
      </div>
      <div className="pe-tool-body"><ErrorBoundary key={tab} sectionName={t.label}><PageSections page={`pe-${tab}`}/>
      {(tab === 'companies' || tab === 'pipeline') && <div className="pe-glance"><PeGlance /></div>}
      {tab === 'companies' && <CompanyOpportunities />}
      {tab === 'funds' && <FundFinder />}
      {tab === 'real-estate' && <RealEstateOpportunities />}
      {tab === 'workbench' && <Workbench />}
      {tab === 'pipeline' && <Pipeline />}
      {tab === 'precedents' && <Precedents />}
      {tab === 'waterfall' && <Waterfall />}
      {tab === 'performance' && <Performance />}
      </ErrorBoundary>
      </div>
    </div>
  );
}

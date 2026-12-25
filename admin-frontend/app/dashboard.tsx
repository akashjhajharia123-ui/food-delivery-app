"use client";

import { rupees } from "./lib";

export type ReportPeriod = "today" | "7d" | "30d";
type LiveStatus = "placed" | "accepted" | "preparing" | "ready" | "picked_up";
type DayStats = {
  orders_placed: number;
  orders_delivered: number;
  orders_cancelled: number;
  delivered_billings_paise: number;
  refund_count: number;
  refunds_paise: number;
};
export type DashboardReport = {
  period: ReportPeriod;
  timezone: string;
  from: string;
  as_of: string;
  live_orders: Record<LiveStatus, number>;
  totals: DayStats & { average_delivered_bill_paise: number };
  daily: (DayStats & { date: string })[];
};

const periods: [ReportPeriod, string][] = [
  ["today", "Today"], ["7d", "Last 7 days"], ["30d", "Last 30 days"],
];
const liveStatuses: [LiveStatus, string][] = [
  ["placed", "Awaiting acceptance"], ["accepted", "Accepted"],
  ["preparing", "Preparing"], ["ready", "Ready for pickup"], ["picked_up", "Picked up"],
];
const series = [
  { key: "orders_placed", name: "Placed", color: "placed" },
  { key: "orders_delivered", name: "Delivered", color: "delivered" },
  { key: "orders_cancelled", name: "Cancelled", color: "cancelled" },
] as const;

const count = (value: number) => value.toLocaleString("en-IN");
const dayLabel = (value: string) => new Date(value + "T00:00:00Z").toLocaleDateString(
  "en-IN", { day: "numeric", month: "short", timeZone: "UTC" },
);
const reportTime = (value: string) => new Date(value).toLocaleString(
  "en-IN", { dateStyle: "medium", timeStyle: "medium", timeZone: "Asia/Kolkata" },
);

function OrderTrend({ daily }: { daily: DashboardReport["daily"] }) {
  const max = Math.max(0, ...daily.flatMap(day => series.map(item => day[item.key])));
  return (
    <section className="panel" aria-labelledby="order-trend-title">
      <div className="panel-title"><h2 id="order-trend-title">Daily order activity</h2></div>
      {max > 0 ? <>
        <div className="trend-legend">
          {series.map(item => <span key={item.key}><i className={"trend-swatch " + item.color}/>{item.name}</span>)}
        </div>
        <div className="trend-scroll">
          <div className="trend-chart" aria-hidden="true">
            <div className="trend-axis"><span>{count(max)}</span><span>0</span></div>
            <div className="trend-groups">
              {daily.map(day => (
                <div className="trend-day" key={day.date}
                  title={dayLabel(day.date) + ": " + series.map(item => item.name + " " + count(day[item.key])).join(", ")}>
                  <div className="trend-bars">
                    {series.map(item => <div key={item.key}
                      className={"trend-bar " + item.color}
                      style={{ height: (day[item.key] / max * 100) + "%" }}/>)}
                  </div>
                  <span>{dayLabel(day.date)}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </> : <p className="muted">No placed, delivered or cancelled orders in this period.</p>}
      <details className="trend-details">
        <summary>View daily figures</summary>
        <div className="table-wrap"><table>
          <thead><tr><th scope="col">Date (IST)</th>
            {series.map(item => <th key={item.key} scope="col">{item.name}</th>)}
            <th scope="col">Delivered billings</th><th scope="col">Wallet refunds</th>
          </tr></thead>
          <tbody>{daily.map(day => <tr key={day.date}>
            <th scope="row">{dayLabel(day.date)}</th>
            {series.map(item => <td key={item.key}>{count(day[item.key])}</td>)}
            <td>{rupees(day.delivered_billings_paise)}</td><td>{rupees(day.refunds_paise)}</td>
          </tr>)}</tbody>
        </table></div>
      </details>
    </section>
  );
}

export function DashboardMetrics({ report, error, period, onPeriod, openOrders }: {
  report?: DashboardReport; error?: string; period: ReportPeriod;
  onPeriod: (period: ReportPeriod) => void; openOrders: (status: LiveStatus) => void;
}) {
  const current = report?.period === period ? report : undefined;
  const totals = current?.totals;
  const cards = totals ? [
    ["Orders placed", count(totals.orders_placed)],
    ["Orders delivered", count(totals.orders_delivered)],
    ["Orders cancelled", count(totals.orders_cancelled)],
    ["Delivered billings", rupees(totals.delivered_billings_paise)],
    ["Wallet refunds", rupees(totals.refunds_paise)],
    ["Average delivered bill", rupees(totals.average_delivered_bill_paise)],
  ] : [];
  return <>
    <section className="panel" aria-labelledby="live-orders-title">
      <div className="panel-title dashboard-section-title">
        <h2 id="live-orders-title">Live order status</h2>
        {current && <span className="muted">Updated {reportTime(current.as_of)} IST</span>}
      </div>
      {error ? <p role="alert" className="error">Report unavailable: {error}</p> :
        current ? <div className="live-status-grid">
          {liveStatuses.map(([status, name]) => <button key={status}
            className="live-status" onClick={() => openOrders(status)}>
            <strong>{count(current.live_orders[status])}</strong><span>{name}</span>
          </button>)}
        </div> : <p className="muted">Order metrics are not available yet.</p>}
    </section>
    <section className="panel" aria-labelledby="report-title">
      <div className="panel-title dashboard-section-title">
        <div><h2 id="report-title">Operational summary</h2><p className="muted report-period-note">Calendar days in IST</p></div>
        <div className="tabs report-periods" role="group" aria-label="Report period">
          {periods.map(([key, name]) => <button type="button" key={key}
            className={period === key ? "small" : "small secondary"}
            aria-pressed={period === key} onClick={() => onPeriod(key)}>{name}</button>)}
        </div>
      </div>
      {totals && !error ? <>
        <div className="report-cards">
          {cards.map(([name, value]) => <div className="report-card" key={name}>
            <span>{name}</span><strong>{value}</strong>
            {name === "Wallet refunds" && <small>{count(totals.refund_count)} refund transactions</small>}
          </div>)}
        </div>
        <p className="muted">Delivered billings are gross order totals, excluding tips. Wallet refunds are reported when credited and are shown separately; these figures are not net revenue or profit.</p>
      </> : <p className="muted">No report to display. Select a period or use Refresh to retry.</p>}
    </section>
    {current && !error && <OrderTrend daily={current.daily}/>}
  </>;
}

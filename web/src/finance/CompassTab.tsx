import { useState } from "react";

import { istanbulToday } from "./format";
import { PayrollTab } from "./PayrollTab";
import { SalaryMonth, type SalaryView } from "./SalaryMonth";
import type { TabProps } from "./ui";

type View = SalaryView | "records";

const VIEWS: { key: View; label: string }[] = [
  { key: "salaries", label: "2027 maaşları" },
  { key: "pay", label: "Ay ödeme tablosu" },
  { key: "prim", label: "Prim" },
  { key: "records", label: "Ödeme kayıtları" },
];

/** Varsayılan ay: 2027'den önce Ocak 2027 (maaş listesi o yılın). */
function defaultMonth(): string {
  const now = istanbulToday().slice(0, 7);
  return now < "2027-01" ? "2027-01" : now;
}

/** Maaş ve prim: yılın kesin maaşları, ayın ödeme tablosu (maaş + prim), prim tabloları ve ödeme kayıtları
 * (net → brüt → işveren maliyeti; bilanço, gelir tablosu ve fazla nakit buradan beslenir). */
export function CompassTab(props: TabProps) {
  const [view, setView] = useState<View>("salaries");
  const [month, setMonth] = useState(defaultMonth);
  return (
    <>
      <div className="seg cp-tabs" role="tablist" aria-label="Bölüm">
        {VIEWS.map((v) => (
          <button key={v.key} role="tab" aria-selected={view === v.key} onClick={() => setView(v.key)}>
            {v.label}
          </button>
        ))}
      </div>
      {view === "records" ? (
        <PayrollTab {...props} />
      ) : (
        <SalaryMonth view={view} month={month} onMonth={setMonth} tick={props.tick} />
      )}
    </>
  );
}

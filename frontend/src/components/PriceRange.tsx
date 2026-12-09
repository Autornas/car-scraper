// Where the asking price sits in the usual range for this car: the pale bar
// is p10-p90 (what 8 in 10 similar cars ask), the darker middle p25-p75, the
// tick the typical price, the dot this car.
import type { CarDetail } from '../api/client'
import { eur } from '../format'

export default function PriceRange({ car }: { car: CarDetail }) {
  if (car.lo == null || car.hi == null || car.expected == null) {
    return <p className="muted">Too few similar cars to say what this car usually costs.</p>
  }
  const min = Math.min(car.price, car.lo) * 0.92
  const max = Math.max(car.price, car.hi) * 1.04
  const at = (value: number) => `${((value - min) / (max - min)) * 100}%`
  const width = (a: number, b: number) => `${((b - a) / (max - min)) * 100}%`
  return (
    <div className="range" aria-label={`Asking ${eur(car.price)}; usual range ${eur(car.lo)} to ${eur(car.hi)}, typical ${eur(car.expected)}`}>
      <div className="range-track">
        <div className="range-outer" style={{ left: at(car.lo), width: width(car.lo, car.hi) }} />
        {car.q25 != null && car.q75 != null && (
          <div className="range-inner" style={{ left: at(car.q25), width: width(car.q25, car.q75) }} />
        )}
        <div className="range-typical" style={{ left: at(car.expected) }} title={`typical ${eur(car.expected)}`} />
        <div className="range-price" style={{ left: at(car.price) }} title={`asking ${eur(car.price)}`} />
      </div>
      <div className="range-labels">
        <span style={{ left: at(car.lo) }}>{eur(car.lo)}</span>
        <span style={{ left: at(car.expected) }}>typical {eur(car.expected)}</span>
        <span style={{ left: at(car.hi) }}>{eur(car.hi)}</span>
      </div>
    </div>
  )
}

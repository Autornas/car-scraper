// Words for a car's fields, shared by the lists and the car page.
import type { CarSummary, Label } from './api/client'

export const LABEL_TEXT: Record<Label, string> = { deal: 'real deal', damaged: 'damaged', fake: 'fake price' }
export const SITE_NAME: Record<CarSummary['source'], string> = { autoplius: 'Autoplius', autogidas: 'Autogidas' }

/** "2.0 d · 135 kW · automatinė": the engine in one line. */
export function engineLine(car: Pick<CarSummary, 'engine_l' | 'fuel' | 'power_kw' | 'gearbox'>) {
  return [car.engine_l && `${car.engine_l} l`, car.fuel, car.power_kw && `${car.power_kw} kW`, car.gearbox]
    .filter(Boolean).join(' · ')
}

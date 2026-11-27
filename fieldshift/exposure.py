"""Assign one exposure history to every season and freeze empirical coefficients."""
import pandas as pd
from .climate import decorate_weather, season_risks, freeze_yield_modifiers
from .simulation import completed_chain


class SeasonExposure:
    def __init__(self, frames_by_name):
        self.days={}
        self.memo={}
        for name,frame in frames_by_name.items():
            weather=decorate_weather(frame)
            self.days[name]={int(y):g for y,g in weather.groupby(weather.date.dt.year)}

    def attach(self,row,scenario):
        fields=("crop","year","planting_date","native_termination_date","harvest_date","flowering_date","grain_fill_start_date")
        key=(scenario,*(row.get(f) for f in fields))
        if key not in self.memo:
            weather=self.days[scenario][row["year"]]
            if row["crop"]=="winter_wheat" and row.get("planting_date"):
                year=int(row["planting_date"][:4])
                if year<row["year"]:
                    weather=pd.concat([self.days[scenario][year],weather],ignore_index=True)
            self.memo[key]=season_risks(row,weather)
        return {**row,**self.memo[key]}

    def fit(self,plans,historical,settings):
        coeff=settings.get("calibrated_climate_coefficients",{})
        if not coeff:
            return {}
        reference=[]
        for p in plans:
            if (p.alpha,p.cover,p.tillage)!=(1,"none","no_till"):
                continue
            rows=completed_chain(historical,"historical",p)[settings["initializations"][0]]
            reference.extend(self.attach(row,"historical") for row in rows if
                        settings["climate_baseline_start"]<=row["year"]<=settings["coefficient_training_end"])
        return freeze_yield_modifiers(reference,coeff)

"""SmartSheet core data-processing engine (Phase 2).

Modules
-------
schema            rule and schema types shared by the other modules, plus safe
                  value parsers (numbers, dates, blanks, whitespace)
data_loader       load CSV / Excel uploads into text DataFrames with clear errors
validators        inspect a DataFrame and summarise its data-quality problems
data_cleaner      configurable cleaning that returns a cleaned copy and a report
data_analyzer     generic profiling plus retail / student / inventory summaries
report_generator  formatted Excel workbooks for cleaned data and reports
presets           ready-made schemas and cleaning configs for the three
                  SmartSheet dataset types

Every public function leaves its input DataFrame unchanged.
"""

__version__ = "2.0.0"

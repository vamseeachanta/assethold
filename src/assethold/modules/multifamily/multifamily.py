import os
import sys
import json
import pathlib
import pprint
from assethold.modules.multifamily.multifamily_analysis import MultiFamily, MultiFamilyCharts
from assethold.modules.multifamily.utilities import add_and_get_output_folder


def run_analysis(config_filenames: list[str] = []) -> None:
    mf = MultiFamily()
    config_outputs = []
    if len(config_filenames) > 0:
        for config_filename in config_filenames:
            config = mf.get_config_data(config_filename=config_filename)
            config = mf.add_missing_inputs(config=config)
            config = mf.get_metrics(config)

            config_outputs.append(config)
            print("=======================================")
            print("For Project A:")
            pprint.pprint(config['projects'][0])

            parent_path = pathlib.Path(config_filename).parent.absolute()
            output_folder = add_and_get_output_folder(parent_path)

            output_filename = os.path.join(
                output_folder,
                os.path.basename(config_filename).split('.')[0] + '_out.yaml')
            with open(output_filename, 'w') as output_file:
                output_file.write(json.dumps(config, indent=4))

        mfc = MultiFamilyCharts()
        mfc.get_common_chart_data(config_outputs)
        mfc.get_all_charts(output_folder)
    else:
        print("Error: No valid input files are provided")


# Status of the five extensions listed in issue #18 (old private TODO a to e).
#
# a. Tiered LP incentive brackets: ``waterfall_tiers`` under finance.equity,
#    in `src/assethold/modules/multifamily/multifamily_analysis.py`; tests in
#    `tests/modules/multifamily/test_multifamily_waterfall_tiers.py`.
# b. Expense breakdown with a growth rate per category: ``growth_rate`` on an
#    expense category, example `src/assethold/modules/multifamily/multifamily_2_per_category_growth.yaml`.
# c. Market research numbers from a data source: not implemented; the choice
#    of source is an owner decision (issue #18).
# d. Class A and Class B LP shares: ``share_classes`` under
#    finance.equity.limited_partner; tests in
#    `tests/modules/multifamily/test_multifamily_share_classes.py`.
# e. Financial stress tests over the ``sensitivity`` arrays:
#    `src/assethold/modules/multifamily/multifamily_stress.py`; tests in
#    `tests/modules/multifamily/test_multifamily_stress.py`.

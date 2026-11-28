"""Stubs for building models under the CGMES profiles: CGMES 2.4 (CIM 16,
cgmes_2_4_0) and CGMES 3.0 (CIM 17, cgmes_3_0_0), each the merge of all its
sub-profiles. A node-breaker substation and a bus-branch network are loaded
with load_model, then written back with to_documents and reloaded.

Every other test module targets cim18v17. load_model writes the file's
Profile= into os.environ and sets the model scope, both process-global, so
the profile fixture restores them and clears the cached profile afterwards."""

import pytest
from cimgraph.core import get_cim_profile, get_model_authority, get_model_name
from cimgraph.models import BusBranchModel, NodeBreakerModel

import cimtables
from cimtables.diff import diff_models
from cimtables.document import write_documents
from cimtables.writer import to_documents

CGMES_PROFILES = {
    'cgmes_2_4_0': 'cimprofiles.cim16.cgmes_2_4_0',
    'cgmes_3_0_0': 'cimprofiles.cim17.cgmes_3_0_0',
}

_NODE_BREAKER = '''
Object BaseVoltage: mRID=bv_110, nominalVoltage (kV)=110
Object BaseVoltage: mRID=bv_20, nominalVoltage (kV)=20
Object GeographicalRegion: mRID=region
Object SubGeographicalRegion: mRID=subregion, Region=region
Object Substation: mRID=sub_1, Region=subregion
Table VoltageLevel: mRID, Substation, BaseVoltage
    vl_110, sub_1, bv_110
    vl_20,  sub_1, bv_20

Table ConnectivityNode: mRID, ConnectivityNodeContainer
    cn_110_a, vl_110
    cn_110_b, vl_110
    cn_20,    vl_20

Object Breaker: mRID=brk_1, node1=cn_110_a, node2=cn_110_b, normalOpen=false, EquipmentContainer=vl_110
Object ACLineSegment: mRID=line_1, node1=cn_110_b, node2=cn_110_a, BaseVoltage=bv_110, r=1.2, x=4.5, bch=1e-5, length (km)=10
Object PowerTransformer: mRID=xf_1, EquipmentContainer=sub_1
Table PowerTransformerEnd: mRID, PowerTransformer, endNumber, node, BaseVoltage, ratedU (kV), ratedS (MVA), r (pu), x (pu)
    xf_1_e1, xf_1, 1, cn_110_b, bv_110, 110, 40, 0.002, 0.1
    xf_1_e2, xf_1, 2, cn_20,    bv_20,  20,  40, 0,     0
Object EnergyConsumer: mRID=ld_1, node=cn_20, EquipmentContainer=vl_20
Object GeneratingUnit: mRID=gu_1, maxOperatingP (MW)=100, minOperatingP (MW)=0
Object SynchronousMachine: mRID=sm_1, node=cn_110_a, GeneratingUnit=gu_1, ratedS (MVA)=120, EquipmentContainer=vl_110
'''

_BUS_BRANCH = '''
Object GeographicalRegion: mRID=region
Object BaseVoltage: mRID=bv_110, nominalVoltage (kV)=110
Table ACLineSegment: mRID, bus1, bus2, BaseVoltage, r, x, bch
    line_1_2, bus_1, bus_2, bv_110, 1.2, 4.5, 1e-5
    line_2_3, bus_2, bus_3, bv_110, 0.8, 3.0, 8e-6
Object EnergyConsumer: mRID=ld_3, bus=bus_3
'''


@pytest.fixture(params=sorted(CGMES_PROFILES))
def profile(request, monkeypatch):
    monkeypatch.setenv('CIMG_CIM_PROFILE', 'cim18v17')
    monkeypatch.setenv('CIMG_MODEL_AUTHORITY', get_model_authority())
    monkeypatch.setenv('CIMG_MODEL_NAME', get_model_name())
    yield request.param
    monkeypatch.undo()
    for cached in (get_cim_profile, get_model_authority, get_model_name):
        cached.cache_clear()


def _load(tmp_path, profile, text, model_cls=None):
    path = tmp_path / 'model.cimtbl'
    path.write_text(f'Profile = {profile}\n' + text)
    return cimtables.load_model(path, model_cls=model_cls)


def test_node_breaker_model_binds_under_the_profile(tmp_path, profile):
    network = _load(tmp_path, profile, _NODE_BREAKER)
    assert isinstance(network, NodeBreakerModel)
    assert network.cim.__name__ == CGMES_PROFILES[profile]
    assert network.container is network.find_by_mRID('sub_1')

    line = network.find_by_mRID('line_1')
    assert [t.ConnectivityNode.mRID for t in line.Terminals] == ['cn_110_b', 'cn_110_a']
    assert line.length.to('km') == pytest.approx(10)
    # pu on the end's own rating: z_base = 110 kV² / 40 MVA = 302.5 ohm
    end = network.find_by_mRID('xf_1_e1')
    assert end.r.to('ohm') == pytest.approx(0.002 * 302.5)
    assert end.Terminal.ConnectivityNode.mRID == 'cn_110_b'
    assert end.Terminal.ConductingEquipment is network.find_by_mRID('xf_1')


def test_bus_branch_model_binds_under_the_profile(tmp_path, profile):
    network = _load(tmp_path, profile, _BUS_BRANCH, model_cls=BusBranchModel)
    assert isinstance(network, BusBranchModel)
    assert network.container is network.find_by_mRID('region')
    assert {n.mRID for n in network.graph[network.cim.TopologicalNode].values()} == {'bus_1', 'bus_2', 'bus_3'}
    assert [t.TopologicalNode.mRID for t in network.find_by_mRID('line_2_3').Terminals] == ['bus_2', 'bus_3']


@pytest.mark.parametrize('text, model_cls', [(_NODE_BREAKER, None), (_BUS_BRANCH, BusBranchModel)],
                         ids=['node-breaker', 'bus-branch'])
def test_written_model_reloads_unchanged(tmp_path, profile, text, model_cls):
    network = _load(tmp_path, profile, text, model_cls)
    master = write_documents(to_documents(network, 'model'), tmp_path / 'written')
    assert f'Profile = {profile}' in master.read_text()
    assert diff_models(network, cimtables.load_model(master, model_cls=model_cls)) == []

"""Run under TouchDesigner's Python; pair through stdin without persisting a token."""
import asyncio
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[4]/'agent/modules'))
from communication.td_operator_contract import TDOperatorContractError
from touchdesigner.t01_telemetry_panel.t02_operator_client import TDOperatorClient


async def main():
    config=json.loads(sys.stdin.read())
    client=TDOperatorClient(config['session_id'],config['client_instance_id'],config['capability_token'])
    try:
        await client.connect('127.0.0.1',config['port'])
        mark=await client.request('manual_mark','SYNTHETIC-NATIVE-MARK')
        repeated=await client.request('manual_mark','SYNTHETIC-NATIVE-MARK')
        assert mark==repeated and mark['status']=='applied' and mark['durably_recorded']
        forbidden=False
        try:await client.request('start','SYNTHETIC-FORBIDDEN')
        except TDOperatorContractError:forbidden=True
        assert forbidden
        abort=await client.request('abort','SYNTHETIC-NATIVE-ABORT')
        assert abort['status']=='applied' and abort['durably_recorded'] and abort['control_delivery']=='unity_applied'
        print(json.dumps(dict(python_version=sys.version.split()[0],mark=mark,abort=abort,
                              duplicate_stable=True,forbidden_action_blocked=True)))
    finally:await client.close()


if __name__=='__main__':asyncio.run(main())

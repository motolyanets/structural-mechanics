from core.mechanics.node import Node
from core.mechanics.rod import Rod
from core.mechanics.load import Force, Momentum, DistributedForce
from core.mechanics.support import Support


def create_frame_11(params: dict):
    l1 = params["l1"]
    l2 = params["l2"]
    h1 = params["h1"]
    h2 = params["h2"]
    load_index = params["load_index"]
    F = params["F"]
    P = params["P"]
    q = params["q"]
    m = params["m"]

    details = dict()

    node1 = Node(name='A', x=0, y=0)
    node2 = Node(name='2', x=0, y=h1)
    node3 = Node(name='3', x=0, y=h1 * 2)
    node4 = Node(name='B', x=l1, y=h1 * 2 + h2, is_hinge=True)
    node5 = Node(name='5', x=l1 * 1.5, y=h1 * 2 + h2 * 0.5)
    node6 = Node(name='6', x=l1 * 2, y=h1 * 2)
    node7 = Node(name='C', x=l1, y=h1)
    node8 = Node(name='E', x=l1 * 2, y=h1)
    node9 = Node(name='9', x=l1 * 2 + l2, y=h1)
    node10 = Node(name='10', x=l1 * 2 + l2, y=h1 * 2)
    node11 = Node(name='D', x=l1 * 2 + l2, y=0)

    rod1 = Rod(start_node=node1, end_node=node2)
    rod2 = Rod(start_node=node2, end_node=node3)
    rod3 = Rod(start_node=node3, end_node=node4)
    rod5 = Rod(start_node=node8, end_node=node6, is_start_hinge=True)
    rod6 = Rod(start_node=node7, end_node=node8)
    rod7 = Rod(start_node=node8, end_node=node9)
    rod8 = Rod(start_node=node9, end_node=node10)
    rod9 = Rod(start_node=node11, end_node=node9)

    support1 = Support(node=node1, number_of_reactions=2, rotation=90)
    support2 = Support(node=node7, number_of_reactions=1, rotation=90)
    support3 = Support(node=node11, number_of_reactions=2, rotation=90)

    if load_index == 1:
        rod4 = Rod(start_node=node4, end_node=node6)

        load_P = Force(name='P', node=node10, value=P, rotation=180)
        load_F = Force(name='F', node=node2, value=F, rotation=180)
        load_m = Momentum(name='m', node=node10, value=m, rotation=True)
        load_q1 = DistributedForce(name='q1', rod=rod3, value=q, rotation=270)
        load_q2 = DistributedForce(name='q1', rod=rod6, value=q, rotation=270)
        loads = [load_P, load_F, load_m, load_q1, load_q2]

        nodes = [node1, node2, node3, node4, node6, node7, node8, node10, node11]
        rods = [rod1, rod2, rod3, rod4, rod5, rod6, rod7, rod8, rod9]

        details['splitted_frames_order'] = (
            ['A', '2', '3', 'B', '6', 'E'],
            ['C', 'E', '9', '10', 'D']
        )

    else:
        rod4_1 = Rod(start_node=node4, end_node=node5)
        rod4_2 = Rod(start_node=node5, end_node=node6)

        load_P = Force(name='P', node=node2, value=P, rotation=0)
        load_F = Force(name='F', node=node5, value=F, rotation=270)
        load_m = Momentum(name='m', node=node8, value=m, rotation=True)
        load_q1 = DistributedForce(name='q2', rod=rod3, value=q, rotation=0)
        load_q2 = DistributedForce(name='q2', rod=rod8, value=q, rotation=180)
        load_q3 = DistributedForce(name='q2', rod=rod9, value=q, rotation=180)
        loads = [load_P, load_F, load_m, load_q1, load_q2, load_q3]

        nodes = [node1, node2, node3, node4, node5, node6, node7, node8, node9, node10, node11]
        rods = [rod1, rod2, rod3, rod4_1, rod4_2, rod5, rod6, rod7, rod8, rod9]

        details['splitted_frames_order'] = (
            ['A', '2', '3', 'B', '5', '6', 'E'],
            ['C', 'E', '9', '10', 'D']
        )

    supports = [support1, support2, support3]

    details['equation_of_static_determinacy_1'] = ' - (3 * 4) - 12 = 0'
    details['equation_of_static_determinacy_2'] = ' 3 * 3 - 2 * 2 - 5 = 0'

    return nodes, rods, supports, loads, details
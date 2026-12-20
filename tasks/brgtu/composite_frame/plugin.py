import importlib
from typing import Dict, Any

import ezdxf

from services.authocad import keep_only_layout, draw_dimension_chains, draw_frame, safe_zoom_for_work
from services.services import round_up
from tasks.base import TaskPlugin
from tasks.brgtu.composite_frame.loader import CompositeFrameLoader
from core.mechanics.load import Force


class BRGTUCompositeFrame(TaskPlugin):
    task_id = "composite_frame"
    task_name = "Составная рама"
    university = "brgtu"

    def _init_loader(self):
        self.loader = CompositeFrameLoader(self.excel_path)

    def solve(self, cipher: str) -> Dict[str, Any]:
        params = self.loader.load_cipher(cipher)
        circuit_number = params["circuit_number"]

        # Создаем новый DXF документ
        doc = ezdxf.readfile('Шаблон.dxf')
        msp = doc.modelspace()
        msp.delete_all_entities()
        layout = keep_only_layout(doc=doc, layout_name_to_keep='Шаблон (составная рама)')
        base_point = [0, 0]

        task_condition_text = (f'{cipher}\n'
                               f'Схема - {circuit_number}       Нагрузка - {params['load_index']}\n'
                               f"l\\H0.5x;1\\H2.0x;={params['l1']}м          l\\H0.5x;2\\H2.0x;={params['l2']}м\n"
                               f"F = {params['F']}кН\n"
                               f"P = {params['P']}кН\n"
                               f"h\\H0.5x;1\\H2.0x;={params['h1']}м          h\\H0.5x;2\\H2.0x;={params['h2']}м\n"
                               f"q = {params['q']}кН/м\n"
                               f"m = {params['m']}кН*м")
        for entity in layout:
            if entity.dxf.layer == "Условие задачи":
                entity.text = task_condition_text


        print(f"\n{'=' * 60}")
        print(f"Задача: {self.task_name}")
        print(f"ВУЗ: {self.university}")
        print(f"Шифр: {cipher}")
        print(f"Схема: {circuit_number}")
        print(f"\nПараметры:")
        print(f"  l1 = {params['l1']} м")
        print(f"  l2 = {params['l2']} м")
        print(f"  h1 = {params['h1']} м")
        print(f"  h2 = {params['h2']} м")
        print(f"  F = {params['F']} кН")
        print(f"  P = {params['P']} кН")
        print(f"  q = {params['q']} кН/м")
        print(f"  m = {params['m']} кН·м")
        print(f"  load_index = {params['load_index']}")
        print(f"{'=' * 60}")

        def get_circuit_functions(circuit_number):
            # Импортируем модуль динамически
            module = importlib.import_module(f'schemes.brgtu.composite_frame.frame_{circuit_number}')

            try:
                # Получаем функции из модуля
                create_main_frame = getattr(module, f'create_frame_{circuit_number}')

                return create_main_frame

            except (ImportError, AttributeError) as e:
                raise ValueError(f"Схема {circuit_number} не реализована") from e


        create_main_frame = get_circuit_functions(circuit_number)

        # Создаем главную раму и рисуем ее
        nodes, rods, supports, loads, details = create_main_frame(params)

        from core.mechanics.solver import CompositeFrame
        main_frame = CompositeFrame(nodes, rods, supports, loads, details["splitted_frames_order"])

        for entity in layout:
            if entity.dxf.layer == "1.Главная рама" and entity.dxftype() == 'VIEWPORT':
                if entity:
                    entity.dxf.view_center_point = (main_frame.geometrical_center()[0], main_frame.geometrical_center()[1], 0.0)
                    entity.dxf.view_height = main_frame.height() + 0.3
            elif entity.dxf.layer == "сост_степень свободы 1":
                entity.text += details['equation_of_static_determinacy_1']
            elif entity.dxf.layer == "сост_степень свободы 2":
                entity.text += details['equation_of_static_determinacy_2']

        draw_dimension_chains(frame=main_frame, base_point=base_point, msp=msp)
        main_frame, msp, base_point = draw_frame(frame=main_frame, base_point=base_point, msp=msp)

        for i in [1, 2]:
            b_p = [base_point[0], base_point[1] - main_frame.height() * i - 10 * i]
            _, msp, _ = draw_frame(frame=main_frame, base_point=b_p, msp=msp, drowing_stiffnes=False, drowing_loads=False,
                                   drawing_sections=False)
            for entity in layout:
                if entity.dxf.layer == f"ОС{i}" and entity.dxftype() == 'VIEWPORT':
                    if entity:
                        entity.dxf.view_center_point = (main_frame.geometrical_center()[0] + base_point[0],
                                                        main_frame.geometrical_center()[1] - main_frame.height() * i - 10 * i,
                                                        0.0)
                        entity.dxf.view_height = main_frame.height() + 0.3

        reports, parts_of_frame = main_frame.solve_frame()

        for i, s_frame in enumerate(parts_of_frame):
            report = reports[i]
            s_frame.base_point = base_point
            draw_dimension_chains(frame=s_frame, base_point=base_point, msp=msp)
            s_frame, msp, base_point = draw_frame(frame=s_frame, base_point=base_point, msp=msp)

            for entity in layout:
                if entity.dxf.layer == f'сост_Рама {i + 1}' and entity.dxftype() == 'VIEWPORT':
                    if entity:
                        entity.dxf.view_center_point = (s_frame.base_point[0] + s_frame.geometrical_center()[0],
                                                            s_frame.base_point[1] + s_frame.geometrical_center()[1],
                                                            0.0)
                        entity.dxf.view_height = s_frame.height() + 0.3
                elif entity.dxf.layer == f'сост_Рама {i + 1} нахождение опорных реакций':
                    entity.text = report
                # elif entity.dxf.layer == f'сост_Рама {i + 1} расчет эпюры моментов':
                #     entity.text = finding_moments_report

        main_frame.create_sections_for_diagrams()

        print('-------"Эпюра N"-------')

        calculating_N_report = ''
        for rod in main_frame.rods:
            diagram_N = []
            for section in rod.sections:
                section_n, equation = section.sum_n_about_section()
                diagram_N.append(round_up(section_n, 2))
                calculating_N_report += equation + "\n"
            if rod.name in ["E6", "910"]:
                diagram_N.reverse()
                dn = []
                for n in diagram_N:
                    dn.append(-n)
                diagram_N = dn
                rod.diagram_N = diagram_N
            else:
                rod.diagram_N = diagram_N


        main_frame, msp, base_point = draw_frame(frame=main_frame, base_point=base_point, msp=msp, diagram_name="N",
                                                 drawing_sections=True, drowing_loads=False)
        for entity in layout:
            if entity.dxf.layer == f'sf_N' and entity.dxftype() == 'VIEWPORT':
                if entity:
                    entity.dxf.view_center_point = (main_frame.base_point[0] + main_frame.geometrical_center()[0],
                                                    main_frame.base_point[1] + main_frame.geometrical_center()[1],
                                                    0.0)
                    entity.dxf.view_height = main_frame.height() + 0.3
            elif entity.dxf.layer == f'сост_расчет N':
                entity.text = calculating_N_report

        print('-------"Эпюра Q"-------')

        calculating_Q_report = ''
        for rod in main_frame.rods:
            diagram_Q = []
            for section in rod.sections:
                section_q, equation = section.sum_q_about_section()
                diagram_Q.append(round_up(section_q, 2))
                calculating_Q_report += equation + "\n"
            if rod.name in ["E6", "910"]:
                diagram_Q.reverse()
                dq = []
                for q in diagram_Q:
                    dq.append(-q)
                diagram_Q = dq

            rod.diagram_Q = diagram_Q


        main_frame, msp, base_point = draw_frame(frame=main_frame, base_point=base_point, msp=msp, diagram_name="Q",
                                                 drawing_sections=True, drowing_loads=False)
        for entity in layout:
            if entity.dxf.layer == f'sf_Q' and entity.dxftype() == 'VIEWPORT':
                if entity:
                    entity.dxf.view_center_point = (main_frame.base_point[0] + main_frame.geometrical_center()[0],
                                                    main_frame.base_point[1] + main_frame.geometrical_center()[1],
                                                    0.0)
                    entity.dxf.view_height = main_frame.height() + 0.3
            elif entity.dxf.layer == f'сост_расчет Q':
                entity.text = calculating_Q_report


        print('-------"Эпюра M"-------')

        calculating_M_report = ''
        for rod in main_frame.rods:
            diagram_M = []
            for section in rod.sections:
                section_m, equation = section.sum_momentum_about_section()
                diagram_M.append(round_up(section_m, 2))
                calculating_M_report += equation + "\n"
            if rod.name in ["E6", "910"]:
                diagram_M.reverse()
            else:
                dm = []
                for m in diagram_M:
                    dm.append(-m)
                diagram_M = dm
            rod.diagram_M = diagram_M

        main_frame, msp, base_point = draw_frame(frame=main_frame, base_point=base_point, msp=msp, diagram_name="M",
                                                 drawing_sections=True, drowing_loads=False)
        for entity in layout:
            if entity.dxf.layer == f'sf_M' and entity.dxftype() == 'VIEWPORT':
                if entity:
                    entity.dxf.view_center_point = (main_frame.base_point[0] + main_frame.geometrical_center()[0],
                                                    main_frame.base_point[1] + main_frame.geometrical_center()[1],
                                                    0.0)
                    entity.dxf.view_height = main_frame.height() + 0.3
            elif entity.dxf.layer == f'сост_расчет M':
                entity.text = calculating_M_report








        # inner_reactions = []
        # for i, part in enumerate(parts_of_frame):
        #     if i > 1:
        #         break
        #
        #     if inner_reactions:
        #         for reaction in inner_reactions:
        #             if reaction.node in part.nodes:
        #                 new_reaction = Force(
        #                     name=reaction.name,
        #                     node=reaction.node,
        #                     rotation=reaction.rotation + 180,
        #                     value=reaction.value
        #                 )
        #                 part.loads.append(new_reaction)
        #
        #     part.solve_frame()
        #
        #     for reaction in part.finded_reactions:
        #         if reaction not in inner_reactions:
        #             inner_reactions.append(reaction)
        #
        # result = {
        #     "cipher": cipher,
        #     "scheme": circuit_number,
        #     "params": params,
        #     "reactions": {}
        # }
        #
        # for reaction in inner_reactions:
        #     result["reactions"][reaction.name] = {
        #         "value": reaction.value,
        #         "rotation": reaction.rotation
        #     }
        #
        # return result

        safe_zoom_for_work(doc)
        doc.saveas(f'report.dxf')

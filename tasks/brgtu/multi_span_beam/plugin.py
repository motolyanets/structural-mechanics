import importlib
from typing import Dict, Any, List

import ezdxf
import numpy

from core.mechanics.frame import Frame
from core.mechanics.load import DistributedForce, Force
from core.mechanics.solver import SolvableFrame, multiply_M_frames_by_Simpson, MultiSpanBeam
from core.mechanics.solver import CompositeFrame
from services.authocad import draw_frame, draw_node_with_inner_loads, keep_only_layout, draw_dimension_chains, \
    safe_zoom_for_work
from services.services import round_up, relative_error_percent
from tasks.base import TaskPlugin
from tasks.brgtu.multi_span_beam.loader import MultiSpanBeamLoader


class BRGTUMultiSpanBeam(TaskPlugin):
    task_id = "multi_span_beam"
    task_name = "Многопролетная балка"
    university = "brgtu"

    def _init_loader(self):
        self.loader = MultiSpanBeamLoader(self.excel_path)

    def solve(self, cipher: str):
        params = self.loader.load_cipher(cipher)
        circuit_number = params["circuit_number"]
        load_number = params["load_number"]

        # Создаем новый DXF документ
        doc = ezdxf.readfile('Шаблон.dxf')
        msp = doc.modelspace()
        msp.delete_all_entities()
        layout = keep_only_layout(doc=doc, layout_name_to_keep='Шаблон (многопролетная балка)')
        base_point = [0, 0]

        task_condition_text = (f'{cipher}\n'
                               f'Схема балки - {circuit_number}       Схема нагрузки - {load_number}\n'
                               f"a = {params['a']}м    b = {params['b']}м    c = {params['c']}м    d = {params['d']}м\n"
                               f"P\\H0.5x;1\\H2.0x; = {params['P1']}кН\n"
                               f"P\\H0.5x;2\\H2.0x; = {params['P2']}кН\n"
                               f"P\\H0.5x;3\\H2.0x; = {params['P3']}кН\n"
                               f"q\\H0.5x;1\\H2.0x; = {params['q1']}кН/м\n"
                               f"q\\H0.5x;2\\H2.0x; = {params['q2']}кН/м")

        for entity in layout:
            if entity.dxf.layer == "Условие задачи":
                entity.text = task_condition_text

        print(f"\n{'=' * 60}")
        print(f"Задача: {self.task_name}")
        print(f"ВУЗ: {self.university}")
        print(f"Шифр: {cipher}")
        print(f"Схема балки: {circuit_number}")
        print(f"Схема нагрузки: {load_number}")
        print(f"\nПараметры:")
        print(f"  a = {params['a']} м")
        print(f"  b = {params['b']} м")
        print(f"  c = {params['c']} м")
        print(f"  d = {params['d']} м")
        print(f"  P1 = {params['P1']} кН")
        print(f"  P2 = {params['P2']} кН")
        print(f"  P3 = {params['P3']} кН")
        print(f"  q1 = {params['q1']} кН/м")
        print(f"  q2 = {params['q2']} кН/м")
        print(f"{'=' * 60}")

        def get_circuit_functions(circuit_number):
            # Импортируем модуль динамически
            module = importlib.import_module(f'schemes.brgtu.multi_span_beam.beam_{circuit_number}')
            # module2 = importlib.import_module(f'schemes.brgtu.multi_span_beam.load_{load_number}')

            try:
                # Получаем функции из модуля
                create_beam = getattr(module, f'create_beam_{circuit_number}')

                return create_beam

            except (ImportError, AttributeError) as e:
                raise ValueError(f"Схема {circuit_number} не реализована") from e

        create_beam = get_circuit_functions(circuit_number)

        # Создаем главную раму и рисуем ее
        nodes, rods, supports, loads, sections_for_diagram, details = create_beam(params)

        main_beam = MultiSpanBeam(nodes, rods, supports, loads)

        for entity in layout:
            if entity.dxf.layer == "1.Главная рама" and entity.dxftype() == 'VIEWPORT':
                if entity:
                    entity.dxf.view_center_point = (main_beam.geometrical_center()[0], main_beam.geometrical_center()[1], 0.0)
                    entity.dxf.view_height = main_beam.height() + 0.3

        draw_dimension_chains(frame=main_beam, base_point=base_point, msp=msp)
        main_frame, msp, base_point = draw_frame(frame=main_beam, base_point=base_point, msp=msp)
        parts_of_beam = main_beam.split_beam()

        main_beam.base_point = base_point

        inner_reactions = []
        main_beam.finded_reactions = []
        base_point_part_y = base_point[1] - 2
        first_number_of_section = 1

        for i, part in enumerate(parts_of_beam):
            simple_beam_solving_report = f'Балка {part.name} \n'
            if inner_reactions:
                for reaction in inner_reactions:
                    if reaction.node.name[0] in [node.name for node in part.nodes]:
                        new_reaction = Force(
                            name=reaction.name,
                            node=reaction.node,
                            rotation=reaction.rotation + 180,
                            value=reaction.value
                        )
                        part.loads.append(new_reaction)

            simple_beam_solving_report += part.solve_frame()

            for reaction in part.finded_reactions:
                if reaction not in inner_reactions:
                    inner_reactions.append(reaction)

            for finded_reaction in part.finded_reactions:
                if finded_reaction.name in [r.name for r in main_beam.reactions()]:
                    main_beam.finded_reactions.append(finded_reaction)

            first_number_of_section = part.create_sections_for_diagrams(first_number=first_number_of_section)

            finding_q_report = ''
            finding_moments_report = ''
            for rod in part.rods:
                section_m_equation = rod.calculate_diagram_m()
                finding_moments_report += section_m_equation + '\n'
                section_q_equation = rod.calculate_diagram_q()
                finding_q_report += section_q_equation + '\n'
            finding_moments_report = finding_moments_report.replace('\n\n', '\n')
            finding_moments_report = finding_moments_report.replace('= =', '=')
            finding_q_report = finding_q_report.replace('\n\n', '\n')
            finding_q_report = finding_q_report.replace('= =', '=')

            simple_beam_solving_report += finding_q_report
            simple_beam_solving_report += finding_moments_report

            base_point_part_y -= 0.6
            base_point_part = [0, base_point_part_y]

            part, msp, _ = draw_frame(frame=part, base_point=base_point_part, msp=msp, drowing_loads=False, drawing_sections=True)

            for entity in layout:
                if entity.dxf.layer == f'msb_балка {i + 1} отчет':
                    entity.text = simple_beam_solving_report

            # base_point_part_y -= 2
            # base_point_part = [0, base_point_part_y]
            #
            # part, msp, _ = draw_frame(frame=part, base_point=base_point_part, msp=msp, drowing_loads=False, drawing_sections=True)

        # main_beam.create_sections_for_diagrams()
        # finding_moments_report = ''
        # finding_q_report = ''
        # finding_n_report = ''
        # for rod in main_beam.rods:
        #     section_m_equation = rod.calculate_diagram_m()
        #     finding_moments_report += section_m_equation + '\n'
        #     section_q_equation = rod.calculate_diagram_q()
        #     finding_q_report += section_q_equation + '\n'
        #     section_n_equation = rod.calculate_diagram_n()
        #     finding_n_report += section_n_equation + '\n'
        # finding_moments_report = finding_moments_report.replace('\n\n', '\n')
        # finding_moments_report = finding_moments_report.replace('= =', '=')
        #
        # fm_frame, msp, base_point = draw_frame(frame=main_beam, base_point=base_point, diagram_name='M', msp=msp,
        #                                        accuracy=2, drawing_nodes=False, drawing_sections=True)
        # fm_frame, msp, base_point = draw_frame(frame=main_beam, base_point=base_point, diagram_name='Q', msp=msp,
        #                                        accuracy=2, drawing_nodes=False, drawing_sections=True)
        # fm_frame, msp, base_point = draw_frame(frame=main_beam, base_point=base_point, diagram_name='N', msp=msp,
        #                                        accuracy=2, drawing_nodes=False, drawing_sections=True)

        safe_zoom_for_work(doc)
        doc.saveas(f'report.dxf')


        # for i in [1, 2, 3]:
        #     b_p = [base_point[0], base_point[1] - main_frame.height() * i - 10 * i]
        #     _, msp, _ = draw_frame(frame=main_frame, base_point=b_p, msp=msp, drowing_stiffnes=False, drowing_loads=False,
        #                            drawing_sections=False)
        #     for entity in layout:
        #         if entity.dxf.layer == f"ОС{i}" and entity.dxftype() == 'VIEWPORT':
        #             if entity:
        #                 entity.dxf.view_center_point = (main_frame.geometrical_center()[0] + base_point[0],
        #                                                 main_frame.geometrical_center()[1] - main_frame.height() * i - 10 * i,
        #                                                 0.0)
        #                 entity.dxf.view_height = main_frame.height() + 0.3
        #
        # # Отрисовываем основную систему МП
        # _, _, _, ps_fm_loads, _ = new_fm_frame(params)
        #
        # ed_diagrams = []
        # for load in ps_fm_loads:
        #     if load != 'p' and load != 'k':
        #         ed_diagrams.append(load)
        #
        # # Создаем единичные рамы МС
        # ed_diagrams_with_p = ed_diagrams.copy()
        # ed_diagrams_with_p.append('p')
        # ed_diagrams_with_p.append('k')
        # fm_frames = []
        #
        # for diagram in ed_diagrams_with_p:
        #     print(f'Расчет эпюры М{diagram} метода сил')
        #     fm_nodes, fm_rods, fm_supports, fm_loads, _ = new_fm_frame(params)
        #
        #     if 'splitted_frames_order' in fm_details:
        #         frame = CompositeFrame(name=f'{diagram}', nodes=fm_nodes, rods=fm_rods, supports=fm_supports,
        #                                     loads=fm_loads[diagram],
        #                                     splitted_frames_order=fm_details['splitted_frames_order'])
        #     else:
        #         frame = SolvableFrame(name=f'{diagram}', nodes=fm_nodes, rods=fm_rods, supports=fm_supports,
        #                                    loads=fm_loads[diagram]).classify_part()
        #     fm_frames.append(frame)
        #
        # # Расчитываем единичные рамы МС
        # for fm_frame in fm_frames:
        #     report = fm_frame.solve_frame()
        #     fm_frame.base_point = base_point
        #     fm_frame.create_sections_for_diagrams()
        #     finding_moments_report = ''
        #     for rod in fm_frame.rods:
        #         section_equation = rod.calculate_diagram_m()
        #         finding_moments_report += section_equation + '\n'
        #     finding_moments_report = finding_moments_report.replace('\n\n', '\n')
        #     finding_moments_report = finding_moments_report.replace('= =', '=')
        #
        #     fm_frame, msp, base_point = draw_frame(frame=fm_frame, base_point=base_point, diagram_name='M', msp=msp,
        #                                            accuracy=3, drawing_nodes=False)
        #
        #     for entity in layout:
        #         if entity.dxf.layer == f'sf_M{fm_frame.name}' and entity.dxftype() == 'VIEWPORT':
        #             if entity:
        #                 entity.dxf.view_center_point = (fm_frame.base_point[0] + fm_frame.geometrical_center()[0],
        #                                                     fm_frame.base_point[1] + fm_frame.geometrical_center()[1],
        #                                                     0.0)
        #                 entity.dxf.view_height = fm_frame.height() + 0.3
        #         elif entity.dxf.layer == f'sf_M{fm_frame.name} нахождение опорных реакций':
        #             entity.text = report
        #         elif entity.dxf.layer == f'sf_M{fm_frame.name} расчет эпюры моментов':
        #             entity.text = finding_moments_report
        #
        # # Расчитываем эпюру Ms и отрисовываем ее
        # fm_nodes, fm_rods, fm_supports, fm_loads, _ = new_fm_frame(params)
        # s_fm_frame = SolvableFrame(name='s', nodes=fm_nodes, rods=fm_rods, supports=fm_supports, loads=None)
        # for rod in s_fm_frame.rods:
        #     rod.diagram_M = [0, 0]
        #     for i in ed_diagrams:
        #         for fr in fm_frames:
        #             if fr.name == i:
        #                 for rod1 in fr.rods:
        #                     if rod1.name == rod.name:
        #                         rod.diagram_M[0] += rod1.diagram_M[0]
        #                         rod.diagram_M[1] += rod1.diagram_M[1]
        #                         break
        #                 break
        # s_fm_frame, msp, base_point = draw_frame(frame=s_fm_frame, base_point=base_point, diagram_name='M', msp=msp,
        #                                          accuracy=3)
        # for entity in layout:
        #     if entity.dxf.layer == 'sf_Ms' and entity.dxftype() == 'VIEWPORT':
        #         if entity:
        #             entity.dxf.view_center_point = (s_fm_frame.base_point[0] + s_fm_frame.geometrical_center()[0],
        #                                             s_fm_frame.base_point[1] + s_fm_frame.geometrical_center()[1],
        #                                             0.0)
        #             entity.dxf.view_height = s_fm_frame.height() + 0.3
        #
        #
        #
        # odds_text = '\n\n'
        # for frame in fm_frames:
        #     if frame.name == '1':
        #         fm_frame_1 = frame
        #     elif frame.name == '2':
        #         fm_frame_2 = frame
        #     elif frame.name == '3':
        #         fm_frame_3 = frame
        #     elif frame.name == 'p':
        #         fm_frame_p = frame
        #     elif frame.name == 'k':
        #         fm_frame_k = frame
        #
        # delta_11_text, delta_11 = multiply_M_frames_by_Simpson(frame1=fm_frame_1, frame2=fm_frame_1)
        # delta_12_text, delta_12 = multiply_M_frames_by_Simpson(frame1=fm_frame_1, frame2=fm_frame_2)
        # delta_13_text, delta_13 = multiply_M_frames_by_Simpson(frame1=fm_frame_1, frame2=fm_frame_3)
        # delta_22_text, delta_22 = multiply_M_frames_by_Simpson(frame1=fm_frame_2, frame2=fm_frame_2)
        # delta_23_text, delta_23 = multiply_M_frames_by_Simpson(frame1=fm_frame_2, frame2=fm_frame_3)
        # delta_33_text, delta_33 = multiply_M_frames_by_Simpson(frame1=fm_frame_3, frame2=fm_frame_3)
        # delta_1p_text, delta_1p = multiply_M_frames_by_Simpson(frame1=fm_frame_1, frame2=fm_frame_p)
        # delta_2p_text, delta_2p = multiply_M_frames_by_Simpson(frame1=fm_frame_2, frame2=fm_frame_p)
        # delta_3p_text, delta_3p = multiply_M_frames_by_Simpson(frame1=fm_frame_3, frame2=fm_frame_p)
        #
        # odds_text += (f'δ\\H0.5x;11\\H2.0x; = {delta_11_text}\n' + '\n' + f'δ\\H0.5x;12\\H2.0x; = {delta_12_text}\n' + '\n' +
        #               f'δ\\H0.5x;13\\H2.0x; = {delta_13_text}\n' + '\n' + f'δ\\H0.5x;22\\H2.0x; = {delta_22_text}\n' + '\n' +
        #               f'δ\\H0.5x;23\\H2.0x; = {delta_23_text}\n' + '\n' + f'δ\\H0.5x;33\\H2.0x; = {delta_33_text}\n' + '\n' +
        #               f'Δ\\H0.5x;1p\\H2.0x; = {delta_1p_text}\n' + '\n' + f'Δ\\H0.5x;2p\\H2.0x; = {delta_2p_text}\n' + '\n' +
        #               f'Δ\\H0.5x;3p\\H2.0x; = {delta_3p_text}')
        # for entity in layout:
        #     if entity.dxf.layer == 'Определение коэффициентов при неизвестных':
        #         entity.text += odds_text
        #
        # print(f'δ11 = {delta_11_text}\n')
        # print(f'δ12 = {delta_12_text}\n')
        # print(f'δ13 = {delta_13_text}\n')
        # print(f'δ22 = {delta_22_text}\n')
        # print(f'δ23 = {delta_23_text}\n')
        # print(f'δ33 = {delta_33_text}\n')
        # print(f'Δ1p = {delta_1p_text}\n')
        # print(f'Δ2p = {delta_2p_text}\n')
        # print(f'Δ3p = {delta_3p_text}\n')
        #
        #
        # print('\n-------Универсальная проверка-------')
        # universal_check = '\n\n'
        # delta_ss_text, delta_ss = multiply_M_frames_by_Simpson(frame1=s_fm_frame, frame2=s_fm_frame)
        # universal_check += f'δ\\H0.5x;ss\\H2.0x; = {delta_ss_text}\n'
        # print(f'δss = {delta_ss_text}\n')
        # sum_delta = delta_11 + delta_12 * 2 + delta_13 * 2 + delta_22 + delta_23 * 2 + delta_33
        # uni_check_text = (f'δ\\H0.5x;11\\H2.0x; + δ\\H0.5x;12\\H2.0x;·2 + δ\\H0.5x;13\\H2.0x;·2 + δ\\H0.5x;22\\H2.0x; + '
        #                   f'δ\\H0.5x;23\\H2.0x;·2 + δ\\H0.5x;33\\H2.0x; = {round_up(delta_11,3)}/EI + '
        #                   f'2·{round_up(delta_12,3)}/EI + 2·{round_up(delta_13,3)}/EI + {round_up(delta_22,3)}/EI +'
        #                   f' 2·{round_up(delta_23,3)}/EI + {round_up(delta_33,3)}/EI = {round_up(sum_delta,3)}/EI\n')
        # print(f'δ11 + δ12·2 + δ13·2 + δ22 + δ23·2 + δ33 = {round_up(delta_11,3)}/EI + 2·{round_up(delta_12,3)}/EI + '
        #       f'2·{round_up(delta_13,3)}/EI + {round_up(delta_22,3)}/EI + 2·{round_up(delta_23,3)}/EI + '
        #       f'{round_up(delta_33,3)}/EI = {round_up(sum_delta,3)}/EI\n')
        # E_uni_check, e_text_uni_check = relative_error_percent(delta_ss, sum_delta, tolerance_percent=3)
        # universal_check += '\n' + uni_check_text + '\n' + e_text_uni_check + '\n' + 'Проверка выполняется'
        #
        # for entity in layout:
        #     if entity.dxf.layer == 'Универсальная проверка':
        #         entity.text += universal_check
        #
        #
        # print('-------Столбцовая проверка-------')
        # column_check = '\n\n'
        # delta_sp_text, delta_sp = multiply_M_frames_by_Simpson(frame1=s_fm_frame, frame2=fm_frame_p)
        # column_check += f'δ\\H0.5x;sp\\H2.0x; = {delta_sp_text}\n'
        # print(f'δsp = {delta_sp_text}\n')
        # sum_delta = round_up(delta_1p + delta_2p + delta_3p, 2)
        # col_check_text = (f'Δ\\H0.5x;1p\\H2.0x; + Δ\\H0.5x;2p\\H2.0x; + Δ\\H0.5x;3p\\H2.0x; = {round_up(delta_1p,3)}/EI + '
        #                   f'{round_up(delta_2p,3)}/EI + {round_up(delta_3p,3)}/EI = {round_up(sum_delta,3)}/EI\n')
        # print(f'Δ1p + Δ2p + Δ3p = {delta_1p}/EI + {delta_2p}/EI + {delta_3p}/EI = {sum_delta}/EI\n')
        # E_col_check, e_text_col_check = relative_error_percent(delta_sp, sum_delta, tolerance_percent=3)
        # column_check += '\n' + col_check_text + '\n' + e_text_col_check + '\n' + 'Проверка выполняется'
        #
        # for entity in layout:
        #     if entity.dxf.layer == 'Столбцовая проверка':
        #         entity.text += column_check
        #
        #
        #
        #
        # print('-------Решение системы уравнений-------')
        # eq1 = f'({round_up(delta_11,2)}/EI)·x1 + ({round_up(delta_12,2)}/EI)·x2 +({round_up(delta_13,2)}/EI)·x3 + {round_up(delta_1p,2)}/EI = 0'
        # eq2 = f'({round_up(delta_12,2)}/EI)·x1 + ({round_up(delta_22,2)}/EI)·x2 +({round_up(delta_23,2)}/EI)·x3 + {round_up(delta_2p,2)}/EI = 0'
        # eq3 = f'({round_up(delta_13,2)}/EI)·x1 + ({round_up(delta_23,2)}/EI)·x2 +({round_up(delta_33,2)}/EI)·x3 + {round_up(delta_3p,2)}/EI = 0'
        #
        # system_of_equations_1 = eq1 + '\n' + eq2 + '\n' + eq3 + '\n'
        #
        # print(system_of_equations_1)
        #
        # # Матрица коэффициентов
        # A = numpy.array([[delta_11, delta_12, delta_13],
        #                  [delta_12, delta_22, delta_23],
        #                  [delta_13, delta_23, delta_33]])
        #
        # # Вектор правых частей
        # B = numpy.array([-delta_1p, -delta_2p, -delta_3p])
        #
        # # Решение
        # solution = numpy.linalg.solve(A, B)
        # x1 = float(solution[0])
        # x2 = float(solution[1])
        # x3 = float(solution[2])
        #
        # # x1 = 4.516
        # # x2 = -0.719
        # # x3 = -14.09
        #
        # coef = dict()
        # coef['1'] = x1
        # coef['2'] = x2
        # coef['3'] = x3
        # coef['p'] = 1
        #
        #
        # system_of_equations_2 = f"x1 = {round_up(x1, 3)}\nx2 = {round_up(x2, 3)}\nx3 = {round_up(x3, 3)}\n"
        # print(system_of_equations_2)
        #
        # for entity in layout:
        #     if entity.dxf.layer == 'Система уравнений 1':
        #         entity.text = system_of_equations_1
        #     elif entity.dxf.layer == 'Система уравнений 2':
        #         entity.text = system_of_equations_2
        #
        #
        #
        # print('-------"Эпюра Мок"-------')
        # fm_nodes, fm_rods, fm_supports, fm_loads, _ = new_fm_frame(params)
        # ok_mm_frame = SolvableFrame(name='ok', nodes=fm_nodes, rods=fm_rods, supports=fr_supports, loads=fm_loads['p'])
        # for rod in ok_mm_frame.rods:
        #     rod.diagram_M = [0, 0]
        #     for i in ed_diagrams_with_p:
        #         if i != 'k':
        #             for fr in fm_frames:
        #                 if fr.name == i:
        #                     for rod1 in fr.rods:
        #                         if rod1.name == rod.name:
        #                             if not rod1.diagram_M:
        #                                 break
        #                             if len(rod1.diagram_M) == 2 and len(rod.diagram_M) == 2:
        #                                 rod.diagram_M[0] += rod1.diagram_M[0] * coef[i]
        #                                 rod.diagram_M[1] += rod1.diagram_M[1] * coef[i]
        #                             elif len(rod1.diagram_M) == 3 and len(rod.diagram_M) == 2:
        #                                 rod.diagram_M = [rod.diagram_M[0], (rod.diagram_M[0] + rod.diagram_M[1]) / 2, rod.diagram_M[1]]
        #                                 rod.diagram_M[0] += rod1.diagram_M[0] * coef[i]
        #                                 rod.diagram_M[1] += rod1.diagram_M[1] * coef[i]
        #                                 rod.diagram_M[2] += rod1.diagram_M[2] * coef[i]
        #                             elif len(rod1.diagram_M) == 2 and len(rod.diagram_M) == 3:
        #                                 d_M = [rod1.diagram_M[0], (rod1.diagram_M[0] + rod1.diagram_M[1]) / 2, rod1.diagram_M[1]]
        #                                 rod.diagram_M[0] += d_M[0] * coef[i]
        #                                 rod.diagram_M[1] += d_M[1] * coef[i]
        #                                 rod.diagram_M[2] += d_M[2] * coef[i]
        #                             elif len(rod1.diagram_M) == 3 and len(rod.diagram_M) == 3:
        #                                 rod.diagram_M[0] += rod1.diagram_M[0] * coef[i]
        #                                 rod.diagram_M[1] += rod1.diagram_M[1] * coef[i]
        #                                 rod.diagram_M[2] += rod1.diagram_M[2] * coef[i]
        #                             break
        #     print(f'{rod}.....{rod.diagram_M}')
        #
        #
        # print('\n')
        # print('-------Деформационная проверка-------')
        # deformation_check = '\n\n'
        # fm_nodes, fm_rods, fm_supports, fm_loads, _ = new_fm_frame(params)
        # delta_sok_text, delta_sok = multiply_M_frames_by_Simpson(frame1=s_fm_frame, frame2=ok_mm_frame)
        # print(f'δsok = {delta_sok_text}\n')
        # print(f'δsok = {delta_sok}/EI ≈ 0')
        # if abs(delta_sok) <= 0.1:
        #     print(f"{"\033[92m"}Проверка выполняется{"\033[0m"}\n")
        # else:
        #     print(f"{"\033[91m"}Проверка НЕ выполняется{"\033[0m"}\n")
        #
        # deformation_check += (f'δ\\H0.5x;sok\\H2.0x; = {delta_sok_text}\n' + '\n' + f'δ\\H0.5x;sok\\H2.0x; = {round_up(delta_sok, 4)}/EI ≈ 0\n' +
        #                       'Проверка выполняется')
        #
        # for entity in layout:
        #     if entity.dxf.layer == 'Деформационная проверка':
        #         entity.text += deformation_check
        #
        # # q = [[-0.89, -0.89], [-0.89, -0.89], [3.8, -4.06], [0, 0], [0.3, 0.3], [-0.58, -0.58], [3.5, 3.5]]
        # # i = 0
        # # for rod in ok_mm_frame.rods:
        # #     rod.diagram_Q = q[i]
        # #     i += 1
        #
        #
        # print('-------"Эпюра Q"-------')
        # calculating_Q_report = ''
        # i = 1
        # distr_loads = []
        # for load in ok_mm_frame.loads:
        #     if isinstance(load, DistributedForce):
        #         distr_loads.append(load)
        # for rod in ok_mm_frame.rods:
        #     q = None
        #     for distr_load in distr_loads:
        #         if distr_load.rod.name == rod.name:
        #             q = distr_load
        #
        #     report = rod.calculate_diagram_q(q=q)
        #     calculating_Q_report += report + '\n'
        #     i += 1
        #     print(f'{rod} ------ {rod.diagram_Q}')
        #
        # for entity in layout:
        #     if entity.dxf.layer == 'Расчет эпюры Q':
        #         entity.text = calculating_Q_report
        #
        # if symmetry:
        #     print('\n')
        #     print('-------"Эпюра N"-------')
        #
        #     nodes_for_calculating = ok_mm_frame.calculate_diagram_N()
        #     for rod in ok_mm_frame.rods:
        #         print(f'{rod} ------ {rod.diagram_N}')
        #
        #     ok_mm_frame.base_point = base_point
        #     n_base_point = None
        #     for node_for_calculating in nodes_for_calculating:
        #         msp, n_base_point = draw_node_with_inner_loads(frame=ok_mm_frame, node_name=node_for_calculating.name,
        #                                                        n_base_point=n_base_point, msp=msp, is_drawing_m=False)
        #     for entity in layout:
        #         if entity.dxf.layer == 'sf_N вырезание узлов' and entity.dxftype() == 'VIEWPORT':
        #             if entity:
        #                 entity.dxf.view_center_point = (ok_mm_frame.base_point[0] + ok_mm_frame.geometrical_center()[0],
        #                                                 ok_mm_frame.base_point[1] + ok_mm_frame.geometrical_center()[
        #                                                     1] - 20,
        #                                                 0.0)
        #                 entity.dxf.view_height = ok_mm_frame.height() + 0.3
        #
        #     symmetric_pare_of_rods = main_frame.get_symmetric_pare_of_rods()
        #     for ok_rod in ok_mm_frame.rods:
        #         for pare_of_rods in symmetric_pare_of_rods:
        #             if ok_rod.name in [pare_of_rods[0].name, pare_of_rods[1].name]:
        #                 if not ok_rod.diagram_M or not ok_rod.diagram_Q or not ok_rod.diagram_N:
        #                     raise Exception(f'Стержень {ok_rod} не расчитан')
        #                 else:
        #                     for rod in pare_of_rods:
        #                         if rod.name == ok_rod.name:
        #                             rod.diagram_M = ok_rod.diagram_M
        #                             rod.diagram_Q = ok_rod.diagram_Q
        #                             rod.diagram_N = ok_rod.diagram_N
        #                         if rod.name != ok_rod.name:
        #                             if rod.dx() == 0:
        #                                 rod.diagram_M = [-x for x in ok_rod.diagram_M]
        #                                 rod.diagram_Q = [-x for x in ok_rod.diagram_Q]
        #                                 rod.diagram_N = ok_rod.diagram_N
        #                             else:
        #                                 d_M = ok_rod.diagram_M.copy()
        #                                 d_M.reverse()
        #                                 rod.diagram_M = d_M
        #                                 d_Q = [-x for x in ok_rod.diagram_Q]
        #                                 d_Q.reverse()
        #                                 rod.diagram_Q = d_Q
        #                                 d_N = ok_rod.diagram_N.copy()
        #                                 d_N.reverse()
        #                                 rod.diagram_N = d_N
        #     for rod in main_frame.rods:
        #         if not rod.diagram_M:
        #             rod.diagram_M = [0, 0]
        #         if not rod.diagram_Q:
        #             rod.diagram_Q = [0, 0]
        #     for rod in main_frame.rods:
        #         if not rod.diagram_N:
        #             _ = main_frame.calculate_diagram_N()
        # else:
        #     for main_rod in main_frame.rods:
        #         for ok_rod in ok_mm_frame.rods:
        #             if not ok_rod.diagram_M or not ok_rod.diagram_Q:
        #                 raise Exception(f'Стержень {ok_rod} не расчитан')
        #             else:
        #                 if main_rod.name == ok_rod.name or main_rod.name == ok_rod.name[:-2]:
        #                     main_rod.diagram_M = ok_rod.diagram_M
        #                     main_rod.diagram_Q = ok_rod.diagram_Q
        #                     break
        #         if not main_rod.diagram_M:
        #             main_rod.diagram_M = [0, 0]
        #         if not main_rod.diagram_Q:
        #             main_rod.diagram_Q = [0, 0]
        #
        #     print('\n')
        #     print('-------"Эпюра N"-------')
        #
        #     nodes_for_calculating = main_frame.calculate_diagram_N()
        #     for rod in main_frame.rods:
        #         print(f'{rod} ------ {rod.diagram_N}')
        #
        #     main_frame.base_point = base_point
        #     n_base_point = None
        #     for node_for_calculating in nodes_for_calculating:
        #         msp, n_base_point = draw_node_with_inner_loads(frame=main_frame, node_name=node_for_calculating.name,
        #                                                        n_base_point=n_base_point, msp=msp, is_drawing_m=False)
        #     for entity in layout:
        #         if entity.dxf.layer == 'sf_N вырезание узлов' and entity.dxftype() == 'VIEWPORT':
        #             if entity:
        #                 entity.dxf.view_center_point = (main_frame.base_point[0] + main_frame.geometrical_center()[0],
        #                                                 main_frame.base_point[1] + main_frame.geometrical_center()[
        #                                                     1] - 20,
        #                                                 0.0)
        #                 entity.dxf.view_height = main_frame.height() + 0.3
        #
        # # print('\n')
        # # print('-------"Эпюра N"-------')
        # #
        # # nodes_for_calculating = ok_mm_frame.calculate_diagram_N()
        # # # nodes_for_calculating = [ok_mm_frame.nodes[1], ok_mm_frame.nodes[2], ok_mm_frame.nodes[4], ok_mm_frame.nodes[5]]
        # # # n = [[-7.43, -7.43], [-7.08, -7.08], [-21.37, -21.37], [-14.95, -14.95], [-7.36, -0.78], [-10.35, -10.35], [-10.35, -10.35]]
        # # # i = 0
        # # # for rod in ok_mm_frame.rods:
        # # #     rod.diagram_N = n[i]
        # # #     i += 1
        # # for rod in ok_mm_frame.rods:
        # #     print(f'{rod} ------ {rod.diagram_N}')
        # #
        # # # doc.saveas(f'report.dxf')
        # #
        # #
        # # ok_mm_frame.base_point = base_point
        # # n_base_point = None
        # # for node_for_calculating in nodes_for_calculating:
        # #     msp, n_base_point = draw_node_with_inner_loads(frame=ok_mm_frame, node_name=node_for_calculating.name,
        # #                                                    n_base_point=n_base_point, msp=msp, is_drawing_m=False)
        # # for entity in layout:
        # #     if entity.dxf.layer == 'sf_N вырезание узлов' and entity.dxftype() == 'VIEWPORT':
        # #         if entity:
        # #             entity.dxf.view_center_point = (ok_mm_frame.base_point[0] + ok_mm_frame.geometrical_center()[0],
        # #                                             ok_mm_frame.base_point[1] + ok_mm_frame.geometrical_center()[1] - 20,
        # #                                             0.0)
        # #             entity.dxf.view_height = ok_mm_frame.height() + 0.3
        # #
        # #
        # # if symmetry:
        # #     symmetric_pare_of_rods = main_frame.get_symmetric_pare_of_rods()
        # #     for ok_rod in ok_mm_frame.rods:
        # #         for pare_of_rods in symmetric_pare_of_rods:
        # #             if ok_rod.name in [pare_of_rods[0].name, pare_of_rods[1].name]:
        # #                 if not ok_rod.diagram_M or not ok_rod.diagram_Q or not ok_rod.diagram_N:
        # #                     raise Exception(f'Стержень {ok_rod} не расчитан')
        # #                 else:
        # #                     for rod in pare_of_rods:
        # #                         if rod.name == ok_rod.name:
        # #                             rod.diagram_M = ok_rod.diagram_M
        # #                             rod.diagram_Q = ok_rod.diagram_Q
        # #                             rod.diagram_N = ok_rod.diagram_N
        # #                         if rod.name != ok_rod.name:
        # #                             if rod.dx() == 0:
        # #                                 rod.diagram_M = [-x for x in ok_rod.diagram_M]
        # #                                 rod.diagram_Q = [-x for x in ok_rod.diagram_Q]
        # #                             else:
        # #                                 d_M = ok_rod.diagram_M.copy()
        # #                                 d_M.reverse()
        # #                                 rod.diagram_M = d_M
        # #                                 d_Q = [-x for x in ok_rod.diagram_Q]
        # #                                 d_Q.reverse()
        # #                                 rod.diagram_Q = d_Q
        # #                             rod.diagram_N = ok_rod.diagram_N
        # # else:
        # #     for main_rod in main_frame.rods:
        # #         for ok_rod in ok_mm_frame.rods:
        # #             if not ok_rod.diagram_M or not ok_rod.diagram_Q or not ok_rod.diagram_N:
        # #                 raise Exception(f'Стержень {ok_rod} не расчитан')
        # #             else:
        # #                 if main_rod.name == ok_rod.name:
        # #                     main_rod.diagram_M = ok_rod.diagram_M
        # #                     main_rod.diagram_Q = ok_rod.diagram_Q
        # #                     main_rod.diagram_N = ok_rod.diagram_N
        # #                     break
        #
        # main_frame, msp, base_point = draw_frame(frame=main_frame, base_point=base_point, diagram_name='M',
        #                                           msp=msp,
        #                                           drowing_loads=False, accuracy=2)
        #
        # # for rod in main_frame.rods:
        # #     if not rod.diagram_M:
        # #         rod.diagram_M = [0, 0]
        # #     if not rod.diagram_Q:
        # #         rod.diagram_Q = [0, 0]
        # # for rod in main_frame.rods:
        # #     if not rod.diagram_N:
        # #         _ = main_frame.calculate_diagram_N()
        #
        # for entity in layout:
        #     if entity.dxf.layer == 'sf_Mok' and entity.dxftype() == 'VIEWPORT':
        #         if entity:
        #             entity.dxf.view_center_point = (main_frame.base_point[0] + main_frame.geometrical_center()[0],
        #                                             main_frame.base_point[1] + main_frame.geometrical_center()[1],
        #                                             0.0)
        #             entity.dxf.view_height = main_frame.height() + 0.3
        # main_frame, msp, base_point = draw_frame(frame=main_frame, base_point=base_point, diagram_name='Q', msp=msp,
        #                                           drowing_loads=False, accuracy=2)
        # for entity in layout:
        #     if entity.dxf.layer == 'sf_Q' and entity.dxftype() == 'VIEWPORT':
        #         if entity:
        #             entity.dxf.view_center_point = (main_frame.base_point[0] + main_frame.geometrical_center()[0],
        #                                             main_frame.base_point[1] + main_frame.geometrical_center()[1],
        #                                             0.0)
        #             entity.dxf.view_height = main_frame.height() + 0.3
        #
        # main_frame, msp, base_point = draw_frame(frame=main_frame, base_point=base_point, diagram_name='N', msp=msp,
        #                                           drowing_loads=False, accuracy=2)
        # for entity in layout:
        #     if entity.dxf.layer == 'sf_N' and entity.dxftype() == 'VIEWPORT':
        #         if entity:
        #             entity.dxf.view_center_point = (main_frame.base_point[0] + main_frame.geometrical_center()[0],
        #                                             main_frame.base_point[1] + main_frame.geometrical_center()[1],
        #                                             0.0)
        #             entity.dxf.view_height = main_frame.height() + 0.3
        #
        #
        # print('\n')
        # print('-------"Опорные реакции"-------')
        #
        # main_frame.set_reactions_from_diagrams()
        #
        # for reaction in main_frame.finded_reactions:
        #     print(reaction)
        #
        #
        # print('\n')
        # print('-------Статическая проверка-------')
        # draw_dimension_chains(frame=main_frame, base_point=base_point, msp=msp)
        # main_frame, msp, base_point = draw_frame(frame=main_frame, base_point=base_point, msp=msp)
        #
        # for entity in layout:
        #     if entity.dxf.layer == 'мс_рама для статической проверки' and entity.dxftype() == 'VIEWPORT':
        #         if entity:
        #             entity.dxf.view_center_point = (main_frame.base_point[0] + main_frame.geometrical_center()[0],
        #                                             main_frame.base_point[1] + main_frame.geometrical_center()[1],
        #                                             0.0)
        #             entity.dxf.view_height = main_frame.height() + 0.3
        #
        # static_check = '\n\n'
        # node_name = main_details['node_name_for_static_check']
        # for node in main_frame.nodes:
        #     if node.name == node_name:
        #         node_for_checking = node
        # if node_for_checking:
        #     check_moment, check_equation = main_frame.sum_momentum_about_node(node=node_for_checking)
        # else:
        #     raise Exception("Задано неверное имя узла")
        # static_check_1 = check_equation + '\n' + f'   {round_up(check_moment, 4)} = 0\n' + 'Проверка выполняется\n\n'
        # print(check_equation)
        # print(f'   {check_moment} = 0')
        # if abs(check_moment) <= 0.2:
        #     print(f"{"\033[92m"}Проверка выполняется{"\033[0m"}")
        # else:
        #     print(f"{"\033[91m"}Проверка НЕ выполняется{"\033[0m"}")
        #
        # sum_of_projections, sum_force_expression_names, sum_force_expression_values = main_frame.sum_force_projections('x')
        # print(f'∑x: {sum_force_expression_names} = 0')
        # print(f'    {sum_force_expression_values} = 0')
        # print(f'    {sum_of_projections} = 0')
        # if abs(sum_of_projections) <= 0.2:
        #     print(f"{"\033[92m"}Проверка выполняется{"\033[0m"}")
        # else:
        #     print(f"{"\033[91m"}Проверка НЕ выполняется{"\033[0m"}")
        #
        # static_check_2 = (f'∑x: {sum_force_expression_names} = 0\n' + f'    {sum_force_expression_values} = 0\n' +
        #                   f'    {round_up(sum_of_projections, 4)} = 0\n' + 'Проверка выполняется\n\n')
        #
        # sum_of_projections, sum_force_expression_names, sum_force_expression_values = main_frame.sum_force_projections('y')
        # print(f'∑y: {sum_force_expression_names} = 0')
        # print(f'    {sum_force_expression_values} = 0')
        # print(f'    {sum_of_projections} = 0')
        # if abs(sum_of_projections) <= 0.2:
        #     print(f"{"\033[92m"}Проверка выполняется{"\033[0m"}")
        # else:
        #     print(f"{"\033[91m"}Проверка НЕ выполняется{"\033[0m"}")
        #
        # static_check_3 = (f'∑y: {sum_force_expression_names} = 0\n' + f'    {sum_force_expression_values} = 0\n' +
        #                   f'    {round_up(sum_of_projections, 4)} = 0\n' + 'Проверка выполняется\n')
        #
        # static_check = static_check_1 + static_check_2 + static_check_3
        # for entity in layout:
        #     if entity.dxf.layer == 'Статическая проверка':
        #         entity.text = static_check
        # print(f'\n')
        #
        # print('-------Перемещение точки К-------')
        #
        # delta_kok_text, delta_kok = multiply_M_frames_by_Simpson(frame1=fm_frame_k, frame2=ok_mm_frame)
        # delta_k_text = f'Δ\\H0.5x;k\\H2.0x; = {delta_kok_text}\n'
        # print(f'Δk = {delta_kok_text}\n')
        #
        # for entity in layout:
        #     if entity.dxf.layer == 'Перемещение точки К':
        #         entity.text = delta_k_text
        #
        # fm_frame_k, msp, base_point = draw_frame(frame=fm_frame_k, base_point=base_point, diagram_name='M', msp=msp,
        #                                          accuracy=3)
        #
        # for entity in layout:
        #     if entity.dxf.layer == 'sf_Mk' and entity.dxftype() == 'VIEWPORT':
        #         if entity:
        #             entity.dxf.view_center_point = (fm_frame_k.base_point[0] + fm_frame_k.geometrical_center()[0],
        #                                             fm_frame_k.base_point[1] + fm_frame_k.geometrical_center()[1],
        #                                             0.0)
        #             entity.dxf.view_height = fm_frame_k.height() + 0.3
        #
        # safe_zoom_for_work(doc)
        # doc.saveas(f'report.dxf')
        #
        # print("✅ Расчетная работа решена успешно")
        #
        # m_ok_output = []
        # q_ok_output = []
        # n_ok_output = []
        # for rod in main_frame.rods:
        #     m_ok_output.append(rod.diagram_M)
        #     q_ok_output.append(rod.diagram_Q)
        #     n_ok_output.append(rod.diagram_N)
        #
        # print(m_ok_output)
        # print(q_ok_output)
        # print(n_ok_output)
        #
        # return m_ok_output, q_ok_output, n_ok_output

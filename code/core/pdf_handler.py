#!/usr/bin/env python3
"""
PDF处理核心功能

该模块提供PDF合并和发票字段提取功能。
发票字段提取采用策略模式，通过invoice_extractors模块实现。
"""

import fitz  # PyMuPDF
import os
import time
import tempfile
import shutil
from .invoice_extractors.factory import InvoiceExtractorFactory
from .ofd_converter import OFD_EXTENSIONS, is_ofd_file, render_ofd_pages, OfdConversionError

# 支持的图片文件扩展名（图片文件不提取发票字段，仅参与合并）
IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg'}


def is_image_file(file_path):
    """
    判断文件是否为支持的图片类型

    功能描述:
        根据文件扩展名判断是否为支持的图片文件（png/jpg/jpeg）

    参数:
        file_path: 文件路径

    返回值:
        bool: 是支持的图片文件返回 True，否则返回 False
    """
    if not isinstance(file_path, str) or not file_path:
        return False
    return os.path.splitext(file_path)[1].lower() in IMAGE_EXTENSIONS


# 单张发票旋转只接受这四个顺时针角度；其他值一律视为未旋转。
ROTATION_ANGLES = (0, 90, 180, 270)


def normalize_rotation(angle):
    """
    把任意旋转角度归一到 0 / 90 / 180 / 270（顺时针）

    功能描述:
        台账行、合并条目与菜单累加都调用这里，避免出现 360°、-90°
        或非 90 倍数这类无效角度。非法值（None、字符串、小数）按 0 处理。

    参数:
        angle: 待归一化的角度

    返回值:
        int: 0、90、180 或 270
    """
    try:
        value = int(angle)
    except (TypeError, ValueError):
        return 0
    value %= 360
    if value % 90 != 0:
        return 0
    return value


def pdf_has_usable_text(pdf_path):
    """
    判断 PDF 是否存在可用的文字层（模块级纯函数）

    功能描述:
        供 ``PDFHandler`` 与 UI 台账加载共用：所有页面文字层去空白后
        字符数达到阈值即视为有可用文字层，不进入 OCR 回退。

    参数:
        pdf_path: PDF 文件路径

    返回值:
        bool: 有可用文字层返回 True；打开失败或无文字层返回 False
    """
    try:
        import re
        from .ocr_service import MIN_USABLE_TEXT_CHARS
        with fitz.open(pdf_path) as doc:
            text = ''.join(page.get_text() for page in doc)
        return len(re.sub(r'\s+', '', text)) >= MIN_USABLE_TEXT_CHARS
    except Exception:
        return False


def is_supported_file(file_path):
    """
    判断文件是否为支持处理的文件（PDF / 图片 / OFD）

    功能描述:
        统一判断文件是否可参与合并，覆盖 PDF、图片以及 OFD 三类文件，
        供拖放、目录递归、文件对话框等入口复用。

    参数:
        file_path: 文件路径

    返回值:
        bool: 属于支持类型返回 True，否则返回 False
    """
    if not isinstance(file_path, str) or not file_path:
        return False
    ext = os.path.splitext(file_path)[1].lower()
    return ext == '.pdf' or ext in IMAGE_EXTENSIONS or ext in OFD_EXTENSIONS


class PDFHandler:
    """
    PDF处理器类

    提供PDF合并和发票字段提取功能。
    发票字段提取通过工厂模式自动选择合适的提取器。

    Attributes:
        无实例属性
    """

    def __init__(self):
        """初始化PDF处理器"""
        pass

    def merge_pdfs(self, pdf_paths, output_path, layout, mode='普通', batch_size=50, progress_callback=None):
        """
        合并PDF文件并按指定布局排版

        功能描述:
            将多个PDF文件按指定布局合并成一个PDF，支持大批量文件分批次处理，
            避免一次性加载过多文件导致内存耗尽或打开文件失败。

        参数:
            pdf_paths: 待合并条目列表。每项可以是文件路径字符串，
                       也可以是 {'path': 路径, 'rotation': 顺时针角度} 字典；
                       纯路径等价于角度 0，行为与旧版完全一致
            output_path: 输出文件路径
            layout: 布局类型字符串或字典，如"横向 2x2"
            mode: 模式，可选值：'普通'、'图像'
            batch_size: 每批处理的文件数量，默认50
            progress_callback: 进度回调函数，签名 progress_callback(current, total)

        返回值:
            bool: 合并是否成功
        """
        render_items = self._normalize_render_items(pdf_paths)
        if not render_items:
            return False

        temp_files = []

        try:
            # 解析布局
            layout_config = self._parse_layout(layout)

            # 页边距设置（单位：mm，需转换为点，1点=25.4/72 mm）
            margins_mm = layout_config.get('margins', {'top': 10, 'bottom': 10, 'left': 10, 'right': 10})
            margins_pt = {k: v * 72.0 / 25.4 for k, v in margins_mm.items()}
            margin_top = margins_pt.get('top', 28.35)
            margin_bottom = margins_pt.get('bottom', 28.35)
            margin_left = margins_pt.get('left', 28.35)
            margin_right = margins_pt.get('right', 28.35)

            # 根据布局方向确定页面尺寸
            # 横向布局使用横向A4纸张，竖向布局使用纵向A4纸张
            is_landscape = layout_config['orientation'] == 'landscape'

            if is_landscape:
                page_width = 842  # A4横向宽度
                page_height = 595  # A4横向高度
            else:
                page_width = 595  # A4纵向宽度
                page_height = 842  # A4纵向高度

            # 计算可用区域（扣除四边页边距）
            available_width = page_width - margin_left - margin_right
            available_height = page_height - margin_top - margin_bottom

            total_files = len(render_items)
            expected_temp_count = (total_files + batch_size - 1) // batch_size
            total_steps = total_files + expected_temp_count
            processed_files = 0

            def on_file_processed():
                """单个源文件处理完成后的回调，用于更新进度"""
                nonlocal processed_files
                processed_files += 1
                if progress_callback:
                    progress_callback(processed_files, total_steps)

            # 第一阶段：分批次生成中间PDF
            # 每批单独创建一个临时PDF，避免单个 output_doc 过大导致内存或资源耗尽
            for start in range(0, total_files, batch_size):
                batch = render_items[start:start + batch_size]
                batch_doc = fitz.open()

                try:
                    self._merge_files_into_doc(
                        batch,
                        batch_doc,
                        layout_config,
                        mode,
                        margin_top,
                        margin_bottom,
                        margin_left,
                        margin_right,
                        page_width,
                        page_height,
                        available_width,
                        available_height,
                        on_file_processed
                    )

                    # 保存当前批次到临时文件
                    temp_fd, temp_path = tempfile.mkstemp(suffix='.pdf')
                    os.close(temp_fd)
                    batch_doc.save(temp_path)
                    temp_files.append(temp_path)
                finally:
                    batch_doc.close()

            # 第二阶段：将所有中间PDF合并为最终输出
            output_doc = fitz.open()
            try:
                for idx, temp_path in enumerate(temp_files):
                    with fitz.open(temp_path) as doc:
                        output_doc.insert_pdf(doc)

                    if progress_callback:
                        progress_callback(total_files + idx + 1, total_steps)

                output_doc.save(output_path)
            finally:
                output_doc.close()

            return True

        except Exception as e:
            print(f"合并PDF失败: {str(e)}")
            import traceback
            traceback.print_exc()
            return False

        finally:
            # 清理所有临时文件
            for temp_path in temp_files:
                try:
                    if os.path.exists(temp_path):
                        os.unlink(temp_path)
                except Exception:
                    pass

    @staticmethod
    def _normalize_render_items(entries):
        """
        把合并入参统一成 (路径, 顺时针角度) 元组

        功能描述:
            保持纯路径调用的兼容性：字符串条目按 0° 处理；字典条目读取
            path 与 rotation；不可解析、缺路径的条目直接跳过。

        参数:
            entries: 字符串或 {'path', 'rotation'} 字典组成的列表

        返回值:
            list[tuple[str, int]]: 规范化后的渲染条目
        """
        normalized = []
        for entry in entries or []:
            if isinstance(entry, dict):
                path = entry.get('path')
                rotation = normalize_rotation(entry.get('rotation', 0))
            elif isinstance(entry, (str, os.PathLike)):
                path = os.fspath(entry)
                rotation = 0
            else:
                continue
            if not path:
                continue
            normalized.append((path, rotation))
        return normalized

    def _merge_files_into_doc(self, render_items, output_doc, layout_config, mode,
                              margin_top, margin_bottom, margin_left, margin_right,
                              page_width, page_height,
                              available_width, available_height,
                              file_processed_callback=None):
        """
        将一批PDF/图片文件按布局合并到指定的PDF文档中

        参数:
            render_items: 当前批次的 (路径, 顺时针角度) 条目列表
            output_doc: 目标 fitz 文档对象
            layout_config: 布局配置字典
            mode: 合并模式，'普通' 或 '图像'
            margin_top: 上边距（单位：点）
            margin_bottom: 下边距（单位：点）
            margin_left: 左边距（单位：点）
            margin_right: 右边距（单位：点）
            page_width: 输出页面宽度
            page_height: 输出页面高度
            available_width: 可用区域宽度
            available_height: 可用区域高度
            file_processed_callback: 每处理完一个源文件后的回调函数
        """
        current_page = None
        page_count = 0
        layout_rotate = normalize_rotation(layout_config.get('rotate', 0))

        def prepare_output_page():
            """按需创建新输出页（含分割线、裁切线），并在新页时重置页内计数"""
            nonlocal current_page, page_count
            if page_count % (layout_config['rows'] * layout_config['cols']) != 0:
                return

            # 创建新页（根据方向设置尺寸）
            current_page = output_doc.new_page(width=page_width, height=page_height)
            page_count = 0

            # 如果是多发票页面且已勾选裁切线，绘制分割线
            if layout_config['rows'] * layout_config['cols'] > 1 and layout_config.get('show_crop_marks', False):
                self._draw_dividers(
                    current_page,
                    layout_config,
                    margin_top,
                    margin_left,
                    available_width,
                    available_height
                )

            # 绘制裁切线（如果开启）
            crop_mark_left = layout_config.get('crop_mark_left', 0)
            crop_mark_right = layout_config.get('crop_mark_right', 0)
            if layout_config.get('show_crop_marks', False) and (crop_mark_left > 0 or crop_mark_right > 0):
                self._draw_crop_marks(
                    current_page,
                    crop_mark_left,
                    crop_mark_right,
                    page_width,
                    page_height
                )

        for pdf_path, per_file_rotation in render_items:
            use_override = per_file_rotation != 0
            rotation = per_file_rotation if use_override else layout_rotate
            # 图片 / OFD 文件：作为排版单元插入（OFD 先渲染为图片，每页一个单元）
            if is_image_file(pdf_path):
                unit_images = [pdf_path]
            elif is_ofd_file(pdf_path):
                try:
                    unit_images = render_ofd_pages(pdf_path)
                except OfdConversionError as exc:
                    print(f"OFD 转换失败，已跳过: {pdf_path} - {exc}")
                    unit_images = []
            else:
                unit_images = None

            if unit_images is not None:
                for image_path in unit_images:
                    prepare_output_page()

                    # 计算当前图片在新页中的位置
                    row = page_count // layout_config['cols']
                    col = page_count % layout_config['cols']

                    # 计算每个单元格的尺寸（基于可用区域）
                    cell_width = available_width / layout_config['cols']
                    cell_height = available_height / layout_config['rows']

                    # 计算位置（加上四边页边距偏移）
                    x = margin_left + col * cell_width
                    y = margin_top + row * cell_height

                    # 单张角度优先；未单独设置时沿用布局的全局 rotate
                    gap = 5  # 发票之间的间隙

                    if use_override:
                        pix = self._open_image_pixmap(image_path, 0)
                        pix = self._rotate_pixmap_clockwise(pix, per_file_rotation)
                    else:
                        pix = self._open_image_pixmap(image_path, layout_rotate)

                    img_width = pix.width
                    img_height = pix.height

                    scale_x = (cell_width - gap) / img_width
                    scale_y = (cell_height - gap) / img_height
                    scale = min(scale_x, scale_y)

                    final_width = img_width * scale
                    final_height = img_height * scale

                    offset_x = (cell_width - final_width) / 2
                    offset_y = (cell_height - final_height) / 2

                    # 创建目标矩形（居中放置）
                    target_rect = fitz.Rect(
                        x + offset_x,
                        y + offset_y,
                        x + offset_x + final_width,
                        y + offset_y + final_height
                    )

                    # 插入图片
                    current_page.insert_image(target_rect, pixmap=pix)
                    page_count += 1

                if file_processed_callback:
                    file_processed_callback()
                continue

            # 打开PDF文件
            with fitz.open(pdf_path) as doc:
                # 单张旋转：先把注释（监制章）烘进页面内容，再按角度旋转整页，
                # 避免为 90/180/270 各写一套注释坐标变换。
                bake_failed = False
                if use_override and hasattr(doc, 'bake'):
                    try:
                        doc.bake()
                    except Exception as exc:
                        bake_failed = True
                        print(f"注释烘焙失败，回退栅格化渲染: {pdf_path} - {exc}")

                for i in range(len(doc)):
                    # 检查是否需要创建新页
                    prepare_output_page()

                    # 计算当前页面在新页中的位置
                    row = page_count // layout_config['cols']
                    col = page_count % layout_config['cols']

                    # 计算每个单元格的尺寸（基于可用区域）
                    cell_width = available_width / layout_config['cols']
                    cell_height = available_height / layout_config['rows']

                    # 计算位置（加上四边页边距偏移）
                    x = margin_left + col * cell_width
                    y = margin_top + row * cell_height

                    # 获取源页面
                    src_page = doc[i]
                    # 计算缩放比例（留出小间隙）
                    gap = 5  # 发票之间的间隙
                    src_rect = src_page.rect
                    swapped = rotation in (90, 270)

                    # 90/270 需要交换宽高进行缩放计算，180 保持原宽高
                    if swapped:
                        scale_x = (cell_width - gap) / src_rect.height
                        scale_y = (cell_height - gap) / src_rect.width
                    else:
                        scale_x = (cell_width - gap) / src_rect.width
                        scale_y = (cell_height - gap) / src_rect.height

                    # 使用较小的缩放比例以适应单元格
                    scale = min(scale_x, scale_y)

                    # 计算居中偏移
                    if swapped:
                        scaled_width = src_rect.height * scale
                        scaled_height = src_rect.width * scale
                    else:
                        scaled_width = src_rect.width * scale
                        scaled_height = src_rect.height * scale

                    offset_x = (cell_width - scaled_width) / 2
                    offset_y = (cell_height - scaled_height) / 2

                    # 创建目标矩形（居中放置）
                    target_rect = fitz.Rect(
                        x + offset_x,
                        y + offset_y,
                        x + offset_x + scaled_width,
                        y + offset_y + scaled_height
                    )

                    # 单张旋转：普通模式保留矢量（bake 过的注释随页面一起转），
                    # 图像模式或 bake 不可用时整页栅格化后顺时针旋转。
                    if use_override:
                        if mode == '图像' or bake_failed:
                            pix = doc[i].get_pixmap(dpi=150)
                            pix = self._rotate_pixmap_clockwise(pix, per_file_rotation)
                            current_page.insert_image(target_rect, pixmap=pix)
                        else:
                            # PyMuPDF 的 rotate 以逆时针为正，这里换算成顺时针
                            current_page.show_pdf_page(
                                target_rect,
                                doc,
                                i,
                                rotate=(360 - rotation) % 360
                            )
                        page_count += 1
                        continue

                    # 显示页面到目标矩形
                    if mode == '图像':
                        # 图像模式：先转换为图片再插入
                        src_page = doc[i]
                        # 渲染页面为图片（高分辨率）
                        pix = src_page.get_pixmap(dpi=150)

                        # 如果需要旋转90度，创建旋转后的图片
                        if rotation == 90:
                            # 使用Pixmap的旋转方法（创建新的旋转后的pixmap）
                            from PIL import Image
                            import io

                            # 将pixmap转换为PIL Image
                            img_data = pix.tobytes("png")
                            pil_img = Image.open(io.BytesIO(img_data))
                            # 旋转90度（逆时针）
                            pil_img = pil_img.rotate(90, expand=True)
                            # 转换回bytes
                            img_buffer = io.BytesIO()
                            pil_img.save(img_buffer, format='PNG')
                            img_buffer.seek(0)
                            # 创建新的pixmap
                            pix = fitz.Pixmap(img_buffer)

                        img_width = pix.width
                        img_height = pix.height

                        scale_x = (cell_width - gap) / img_width
                        scale_y = (cell_height - gap) / img_height
                        scale = min(scale_x, scale_y)

                        final_width = img_width * scale
                        final_height = img_height * scale

                        # 插入图像
                        current_page.insert_image(target_rect, pixmap=pix)

                    else:
                        # 普通模式：直接嵌入页面
                        current_page.show_pdf_page(
                            target_rect,
                            doc,
                            i,
                            rotate=rotation
                        )

                        # 额外复制注释对象（包括监制章）
                        src_page = doc[i]
                        annotations = list(src_page.annots()) if src_page.annots() else []
                        print(f"找到 {len(annotations)} 个注释对象")
                        for annot_idx, annot in enumerate(annotations):
                            try:
                                print(f"  注释 {annot_idx + 1}: 类型={annot.type}, 位置={annot.rect}")

                                # 只处理Stamp类型的注释（监制章）
                                if annot.type[0] != 13:  # 13对应Stamp类型
                                    print(f"  跳过非Stamp类型注释")
                                    continue

                                # 方案B：将注释渲染为图片插入（最可靠）
                                # 直接渲染注释区域为图片
                                pix = src_page.get_pixmap(dpi=450, clip=annot.rect)

                                # 处理90度旋转
                                if rotation == 90:
                                    # 先旋转图片
                                    from PIL import Image
                                    import io
                                    # 将pixmap转为PIL Image
                                    img_data = pix.tobytes("png")
                                    pil_img = Image.open(io.BytesIO(img_data))
                                    # 旋转90度（逆时针）
                                    pil_img = pil_img.rotate(90, expand=True)
                                    # 转回bytes
                                    img_buffer = io.BytesIO()
                                    pil_img.save(img_buffer, format='PNG')
                                    img_buffer.seek(0)
                                    # 创建新的pixmap
                                    pix = fitz.Pixmap(img_buffer)

                                    # 计算旋转后的坐标（逆时针旋转90度）
                                    # 原始坐标：(x0,y0) -> (y0, src_rect.width - x1)
                                    new_x0 = x + offset_x + (annot.rect.y0) * scale
                                    new_y0 = y + offset_y + (src_rect.width - annot.rect.x1) * scale
                                    new_x1 = x + offset_x + (annot.rect.y1) * scale
                                    new_y1 = y + offset_y + (src_rect.width - annot.rect.x0) * scale
                                    new_rect = fitz.Rect(new_x0, new_y0, new_x1, new_y1)
                                else:
                                    # 调整注释位置以匹配缩放
                                    new_x0 = x + offset_x + annot.rect.x0 * scale
                                    new_y0 = y + offset_y + annot.rect.y0 * scale
                                    new_x1 = x + offset_x + annot.rect.x1 * scale
                                    new_y1 = y + offset_y + annot.rect.y1 * scale
                                    new_rect = fitz.Rect(new_x0, new_y0, new_x1, new_y1)

                                print(f"  调整后位置: {new_rect}")
                                # 插入渲染后的图片
                                current_page.insert_image(new_rect, pixmap=pix)
                                print(f"  成功将注释渲染为图片插入")

                            except Exception as e:
                                print(f"处理注释失败: {str(e)}")

                    page_count += 1

            if file_processed_callback:
                file_processed_callback()

    def _rotate_pixmap_clockwise(self, pix, angle):
        """
        将 Pixmap 按顺时针角度旋转（90/180/270）

        功能描述:
            PIL 的 ``rotate`` 正值为逆时针，这里统一取负角度实现顺时针，
            与 fitz ``show_pdf_page(rotate=...)`` 及 Qt 预览方向保持一致。

        参数:
            pix: 待旋转的 fitz.Pixmap
            angle: 顺时针角度

        返回值:
            fitz.Pixmap: 旋转后的 pixmap；角度为 0 或失败时返回原对象
        """
        angle = normalize_rotation(angle)
        if angle == 0 or pix is None:
            return pix
        try:
            from PIL import Image
            import io

            img = Image.open(io.BytesIO(pix.tobytes("png")))
            img = img.rotate(-angle, expand=True)
            buffer = io.BytesIO()
            img.save(buffer, format='PNG')
            buffer.seek(0)
            return fitz.Pixmap(buffer)
        except Exception as exc:
            print(f"图片旋转失败，保留原方向: {exc}")
            return pix

    def _open_image_pixmap(self, image_path, rotate=0):
        """
        打开图片文件为 PyMuPDF Pixmap，并按需旋转90度

        功能描述:
            打开图片文件生成 pixmap；rotate 为 90 时先旋转图片再返回。
            当 fitz.Pixmap 无法解析图片时，回退使用 PIL 转换后再生成 pixmap。

        参数:
            image_path: 图片文件路径
            rotate: 旋转角度，目前仅支持 0 或 90

        返回值:
            fitz.Pixmap: 图片对应的 pixmap 对象
        """
        try:
            pix = fitz.Pixmap(image_path)
        except Exception as e:
            print(f"fitz 打开图片失败，回退PIL: {image_path} - {str(e)}")
            from PIL import Image
            import io
            with Image.open(image_path) as pil_img:
                img_buffer = io.BytesIO()
                pil_img.convert('RGB').save(img_buffer, format='PNG')
                img_buffer.seek(0)
            pix = fitz.Pixmap(img_buffer)

        # 旋转90度（逆时针，与现有图像模式一致）
        if rotate == 90:
            from PIL import Image
            import io

            img_data = pix.tobytes("png")
            pil_img = Image.open(io.BytesIO(img_data))
            pil_img = pil_img.rotate(90, expand=True)
            img_buffer = io.BytesIO()
            pil_img.save(img_buffer, format='PNG')
            img_buffer.seek(0)
            pix = fitz.Pixmap(img_buffer)

        return pix

    def _draw_dividers(self, page, layout_config, margin_top, margin_left, available_width, available_height):
        """
        绘制分割线

        Args:
            page: PDF页面对象
            layout_config: 布局配置
            margin_top: 上边距（单位：点）
            margin_left: 左边距（单位：点）
            available_width: 可用宽度
            available_height: 可用高度
        """
        rows = layout_config['rows']
        cols = layout_config['cols']

        # 计算单元格尺寸
        cell_width = available_width / cols
        cell_height = available_height / rows

        # 绘制水平分割线
        for i in range(1, rows):
            y = margin_top + i * cell_height
            self._draw_dashed_line(
                page,
                margin_left, y,
                margin_left + available_width, y,
                dash_length=5,
                gap_length=3,
                color=(0.7, 0.7, 0.7),
                width=0.5
            )

        # 绘制垂直分割线
        for i in range(1, cols):
            x = margin_left + i * cell_width
            self._draw_dashed_line(
                page,
                x, margin_top,
                x, margin_top + available_height,
                dash_length=5,
                gap_length=3,
                color=(0.7, 0.7, 0.7),
                width=0.5
            )

    def _draw_crop_marks(self, page, crop_mark_left_mm, crop_mark_right_mm,
                          page_width, page_height):
        """
        绘制裁切线（仅左右两侧垂直虚线）

        在左右两侧距页面边缘指定距离处绘制垂直虚线，从页面顶部延伸到底部。

        Args:
            page: PDF页面对象
            crop_mark_left_mm: 左侧裁切线距离页面边缘的距离（mm）
            crop_mark_right_mm: 右侧裁切线距离页面边缘的距离（mm）
            page_width: 页面宽度（点）
            page_height: 页面高度（点）
        """
        # 毫米转点（1点=25.4/72 mm）
        mm_to_pt = 72.0 / 25.4

        # 左侧裁切线
        if crop_mark_left_mm > 0:
            x_left = crop_mark_left_mm * mm_to_pt
            self._draw_dashed_line(
                page,
                x_left, 0,
                x_left, page_height,
                dash_length=5, gap_length=3,
                color=(0.7, 0.7, 0.7), width=0.5
            )

        # 右侧裁切线
        if crop_mark_right_mm > 0:
            x_right = page_width - crop_mark_right_mm * mm_to_pt
            self._draw_dashed_line(
                page,
                x_right, 0,
                x_right, page_height,
                dash_length=5, gap_length=3,
                color=(0.7, 0.7, 0.7), width=0.5
            )

    def _draw_dashed_line(self, page, x1, y1, x2, y2, dash_length=5, gap_length=3, color=(0, 0, 0), width=1):
        """
        绘制虚线

        Args:
            page: PDF页面对象
            x1: 起点x坐标
            y1: 起点y坐标
            x2: 终点x坐标
            y2: 终点y坐标
            dash_length: 实线段长度
            gap_length: 空白段长度
            color: 线条颜色
            width: 线条宽度
        """
        import math

        # 计算线段总长度和方向
        dx = x2 - x1
        dy = y2 - y1
        total_length = math.sqrt(dx * dx + dy * dy)

        if total_length == 0:
            return

        # 归一化方向向量
        ux = dx / total_length
        uy = dy / total_length

        # 交替绘制实线和空白
        current = 0
        is_dash = True

        while current < total_length:
            if is_dash:
                # 绘制实线段
                seg_start = current
                seg_end = min(current + dash_length, total_length)
                page.draw_line(
                    fitz.Point(x1 + ux * seg_start, y1 + uy * seg_start),
                    fitz.Point(x1 + ux * seg_end, y1 + uy * seg_end),
                    color=color,
                    width=width
                )
                current = seg_end
            else:
                # 跳过空白段
                current = min(current + gap_length, total_length)

            is_dash = not is_dash

    def _parse_layout(self, layout):
        """
        解析布局配置

        Args:
            layout: 布局类型字符串或字典

        Returns:
            dict: 布局配置
        """
        # 如果传入的是字典，直接使用
        if isinstance(layout, dict):
            # 确保必要的键存在
            default_config = {
                'orientation': 'portrait',
                'rows': 2,
                'cols': 2,
                'rotate': 0
            }
            default_config.update(layout)
            return default_config
        
        # 字符串格式的布局配置（兼容旧版）
        layout_map = {
            # 新格式（不带空格）
            # 横向布局：A4纸横向，发票保持横向不旋转
            "横向2x2": {
                'orientation': 'landscape',  # A4纸横向
                'rows': 2,
                'cols': 2,
                'rotate': 0  # 发票不旋转
            },
            "横向2x4": {
                'orientation': 'landscape',  # A4纸横向
                'rows': 2,
                'cols': 4,
                'rotate': 0  # 发票不旋转
            },
            # 竖向布局：A4纸纵向，发票不旋转
            "竖向1x2": {
                'orientation': 'portrait',  # A4纸纵向
                'rows': 2,
                'cols': 1,
                'rotate': 0
            },
            "竖向1x3": {
                'orientation': 'portrait',  # A4纸纵向
                'rows': 3,
                'cols': 1,
                'rotate': 0
            },
            "竖向2x4": {
                'orientation': 'portrait',  # A4纸纵向
                'rows': 4,
                'cols': 2,
                'rotate': 0
            },
            # 旧格式（带空格，兼容旧配置）
            "横向 2x2": {
                'orientation': 'landscape',
                'rows': 2,
                'cols': 2,
                'rotate': 0
            },
            "横向 2x4": {
                'orientation': 'landscape',
                'rows': 2,
                'cols': 4,
                'rotate': 0
            },
            "竖向 1x2": {
                'orientation': 'portrait',
                'rows': 2,
                'cols': 1,
                'rotate': 0
            },
            "竖向 1x3": {
                'orientation': 'portrait',
                'rows': 3,
                'cols': 1,
                'rotate': 0
            },
            "竖向 2x4": {
                'orientation': 'portrait',
                'rows': 4,
                'cols': 2,
                'rotate': 0
            }
        }

        return layout_map.get(layout, layout_map["横向2x2"])

    def extract_amount(self, pdf_path):
        """
        从PDF中提取金额

        通过工厂模式获取合适的提取器，调用其extract_amount方法

        Args:
            pdf_path: PDF文件路径

        Returns:
            float: 提取的金额，失败返回0.0
        """
        try:
            extractor = InvoiceExtractorFactory.get_extractor(pdf_path)
            if extractor:
                with extractor:
                    return extractor.extract_amount()
        except Exception as e:
            print(f"提取金额失败: {str(e)}")
            return 0.0

        return 0.0

    def extract_invoice_date(self, pdf_path):
        """
        从PDF中提取开票日期

        通过工厂模式获取合适的提取器，调用其extract_invoice_date方法

        Args:
            pdf_path: PDF文件路径

        Returns:
            str: 提取的开票日期，格式为YYYY-MM-DD，失败返回文件修改日期
        """
        try:
            extractor = InvoiceExtractorFactory.get_extractor(pdf_path)
            if extractor:
                with extractor:
                    return extractor.extract_invoice_date()
        except Exception as e:
            print(f"提取开票日期失败: {str(e)}")

        # 返回文件修改日期作为备选
        try:
            mod_time = os.path.getmtime(pdf_path)
            return time.strftime('%Y-%m-%d', time.localtime(mod_time))
        except Exception:
            return time.strftime('%Y-%m-%d', time.localtime())

    def extract_invoice_type(self, pdf_path):
        """
        从PDF中提取发票类型

        通过工厂模式获取合适的提取器，调用其extract_invoice_type方法

        Args:
            pdf_path: PDF文件路径

        Returns:
            str: 提取的发票类型，失败返回"普票"
        """
        try:
            extractor = InvoiceExtractorFactory.get_extractor(pdf_path)
            if extractor:
                with extractor:
                    return extractor.extract_invoice_type()
        except Exception as e:
            print(f"提取发票类型失败: {str(e)}")

        return "普票"

    def extract_product_type(self, pdf_path):
        """
        从PDF中提取商品类型/服务名称

        通过工厂模式获取合适的提取器，调用其extract_product_type方法

        Args:
            pdf_path: PDF文件路径

        Returns:
            str: 提取的商品类型，失败返回"商品"
        """
        try:
            extractor = InvoiceExtractorFactory.get_extractor(pdf_path)
            if extractor:
                with extractor:
                    return extractor.extract_product_type()
        except Exception as e:
            print(f"提取商品类型失败: {str(e)}")
            return "商品"

        return "商品"

    def extract_buyer_name(self, pdf_path):
        """
        从PDF中提取买方（购买方）名称

        通过工厂模式获取合适的提取器，调用其extract_buyer_name方法

        Args:
            pdf_path: PDF文件路径

        Returns:
            str: 提取的买方名称，失败返回"购买方"
        """
        try:
            extractor = InvoiceExtractorFactory.get_extractor(pdf_path)
            if extractor:
                with extractor:
                    return extractor.extract_buyer_name()
        except Exception as e:
            print(f"提取买方名称失败: {str(e)}")
            return "购买方"

        return "购买方"

    def extract_seller_name(self, pdf_path):
        """
        从PDF中提取销方（销售方）名称

        通过工厂模式获取合适的提取器，调用其extract_seller_name方法

        Args:
            pdf_path: PDF文件路径

        Returns:
            str: 提取的销售方名称，失败返回"销售方"
        """
        try:
            extractor = InvoiceExtractorFactory.get_extractor(pdf_path)
            if extractor:
                with extractor:
                    return extractor.extract_seller_name()
        except Exception as e:
            print(f"提取销方名称失败: {str(e)}")
            return "销售方"

        return "销售方"

    def extract_invoice_code(self, pdf_path):
        """
        从PDF中提取发票号码

        通过工厂模式获取合适的提取器，调用其extract_invoice_code方法

        Args:
            pdf_path: PDF文件路径

        Returns:
            str: 提取的发票号码，失败返回空字符串
        """
        try:
            extractor = InvoiceExtractorFactory.get_extractor(pdf_path)
            if extractor:
                with extractor:
                    return extractor.extract_invoice_code()
        except Exception as e:
            print(f"提取发票号码失败: {str(e)}")
            return ""

        return ""

    def extract_tax_amount(self, pdf_path):
        """
        从PDF中提取税额

        通过工厂模式获取合适的提取器，调用其extract_tax_amount方法

        Args:
            pdf_path: PDF文件路径

        Returns:
            float: 提取的税额，失败返回0.0
        """
        try:
            extractor = InvoiceExtractorFactory.get_extractor(pdf_path)
            if extractor:
                with extractor:
                    return extractor.extract_tax_amount()
        except Exception as e:
            print(f"提取税额失败: {str(e)}")
            return 0.0

        return 0.0

    def _pdf_has_usable_text(self, pdf_path):
        """
        判断 PDF 是否存在可用的文字层

        功能描述:
            用于「文字层优先、OCR 回退」判定：仅当所有页面文字层去空白后
            字符数低于阈值（扫描件/纯图片 PDF）时才允许进入 OCR 回退。

        参数:
            pdf_path: PDF 文件路径

        返回值:
            bool: 有可用文字层返回 True，否则返回 False
        """
        return pdf_has_usable_text(pdf_path)

    def _extract_by_ocr(self, file_path):
        """
        OCR 回退提取入口（仅图片或无文字层 PDF 调用）

        功能描述:
            检查 OCR 开关与运行时可用性，调用本地 OCR 服务识别并解析字段。
            任何异常都只记录日志并返回 None，不影响文件参与合并打印。

        参数:
            file_path: 图片或 PDF 文件路径

        返回值:
            dict or None: OCR 字段字典（含 _source='ocr' 等标记），失败返回 None
        """
        try:
            from .ocr_service import is_ocr_enabled, get_ocr_service
            if not is_ocr_enabled():
                return None
            service = get_ocr_service()
            if not service.available():
                return None
            return service.extract_invoice_fields(file_path)
        except Exception as e:
            print(f"OCR 提取发票信息失败: {str(e)}")
            return None

    def extract_all_invoice_info(self, pdf_path):
        """
        一次性提取所有发票信息

        功能描述:
            文字层优先：PDF 优先走既有票种 extractor（OFD 维持现状）；
            仅图片文件、或文字层为空/无可用文字层的扫描件 PDF，才在 OCR
            启用且可用时回退到本地 OCR 识别。

        参数:
            pdf_path: 文件路径（PDF / 图片 / OFD）

        返回值:
            dict or None: 包含所有字段信息的字典，无法识别则返回 None
                - amount: 金额
                - invoice_date: 开票日期
                - invoice_type: 发票类型
                - product_type: 商品类型
                - buyer_name: 购买方名称
                - seller_name: 销售方名称
                - OCR 结果额外包含 _source='ocr'、_confidence、_needs_review
        """
        try:
            # 图片文件：仅 OCR 启用且可用时回退识别，否则保持既有行为
            if is_image_file(pdf_path):
                return self._extract_by_ocr(pdf_path)

            # OFD 维持现状（由 OFD 提取路径处理）
            if is_ofd_file(pdf_path):
                return None

            extractor = InvoiceExtractorFactory.get_extractor(pdf_path)

            if extractor:
                with extractor:
                    return extractor.extract_all()

            # 无匹配提取器：有可用文字层说明不是扫描件，不回退 OCR
            if pdf_path.lower().endswith('.pdf') and self._pdf_has_usable_text(pdf_path):
                return None

            # 无文字层 PDF（扫描件）→ OCR 回退
            return self._extract_by_ocr(pdf_path)
        except Exception as e:
            print(f"提取发票信息失败: {str(e)}")
            return None

# -*- coding: utf-8 -*-
"""Tecan FluentControl worktable assembly-tree parser (VxData model).

Pure Python 3.11, stdlib only.

WHAT THIS MODULE DOES
---------------------
Reads the VisionX "VxData" XML store shipped with FluentControl and turns a
workspace instance tree (``Workspaces/*.xwsp``) into an absolute 4x4 transform
per component, ready for a renderer.

Data root (default, overridable with ``VX_WORKTABLE_ROOT`` or ``FLUENT_WORKTABLE``;
defaults live in :mod:`core.paths`)::

    <FLUENT_WORKTABLE>\
        Workspaces\*.xwsp   work-area instance tree (what the user assembled)
        Components\\*.xcmp   component / carrier / nest / wall templates
        Sites\\*.xsit        site (slot) templates
        Connectors\\*.xcon   connector templates: site -> child component binding
        Meshes\\*.xmsh       render meshes (named by guid)
        Textures\\*.xtx

THE CHAIN (each step verified against the shipped data, see
``probe/FINDINGS_worktable_placement.md``)::

    VxData/PayloadData/WorktableWorkspace/RuntimeWorkspace/Worktables/*/Value
      Position_x0020_in_x0020_parent   -> placement of the worktable itself
      Frame                            -> the worktable frame instance
        CarrierOrLabwareTemplateGUID   -> Components/<guid>.xcmp
        Arrangements/Arrangement       -> TemplateID == xcmp
                                          ArrangementTemplate/InternalID
          Sites/KeyValueOfintSite...   -> one site instance
            BaseTemplateGuid           -> Sites/<guid>.xsit   (slot geometry)
            ConnectorTemplateGuid      -> Connectors/<guid>.xcon
                                          (offset+rotation of the child in
                                           the site frame)
            ConnectedComponent         -> the child actually placed there
              CarrierOrLabwareTemplateGUID -> Components/<guid>.xcmp
              Arrangements/...             -> recurse

Positions are millimetres.  ``ArrangementTemplate/PositionInParent`` is the
arrangement origin in the *parent component* frame; the individual slot offset
inside an arrangement comes from the ``SitesIn[XYZ]`` x ``SiteSpacingIn[XYZ]``
grid indexed by the site's ordinal ``Key`` (+ the per-slot ``SiteOffsets``
value, see below).  Enumeration order **as implemented** is Z fastest, then Y,
then X::

    iz = key %  sz ;  iy = (key // sz) % sy ;  ix = key // sz // sy
    offset = (ix*spx, iy*spy, iz*spz)

(An earlier revision of the findings document stated ``key = (z*SitesInX + x)
*SitesInY + y`` (Y fastest).  That formula does not match this code.  The two
only differ when ``Sy > 1 and Sz > 1`` and no such arrangement exists in the
shipped store: all 32 templates with ``SitesInZ > 1`` have ``SitesInX =
SitesInY = 1``, so no output changes -- but the code, not the old formula, is
the definition.)

``SiteOffsets`` (``KeyValueOfintVector3DOWqAvU1B``) is a **per-slot absolute
correction**, not float noise: across the 1063 shipped arrangement templates it
carries 4137 entries of which **913 are non-zero**, the largest component is
**480 mm**, and **153** templates have a different entry count than
``SitesInX*SitesInY*SitesInZ``.  For ``5 Landscape 7mm Nest_FES``
(``SitesIn=(1,6,1)``, ``SiteSpacingInY=0``) the six slots are positioned
*entirely* by these corrections, so dropping them collapses all six slots onto
one point.  ``worktable.py audit`` lists the 153 templates.

Site ``Orientation`` (a 3x3 rotation about Z, 0/90/180/270 deg) rotates the site
frame; the connector ``Orientation`` additionally rotates the child inside it.

CONVENTIONS AND FRAME
---------------------
* units: millimetres.
* X = worktable width, Y = depth, Z = up (Z+ points away from the table).
* matrices are column-vector 4x4 (OpenGL style): ``world = M @ [x,y,z,1]``.
  ``matrix[i][3]`` is the translation, ``matrix[3] == [0,0,0,1]``.
* rotations produced by this data are about Z only (verified: every site and
  connector matrix in the store is 0/90/180/270 deg about Z).
* **mesh local origin**: the root worktable node keeps the raw identity matrix
  and ``size = [1979, 606.5, 137]``, i.e. its own box spans z 0..137.  The data
  says otherwise: the side/front/back-wall sites of that very component sit at
  z = -137 (frame bottom) and the deck grid slots sit at z ~ -4, so the shipped
  mesh has its local origin on the **top** face and the frame occupies
  z in [-137, 0].  The resolver does not move the matrix (that would break every
  consumer that already applies the offset); it publishes the correction as
  data instead: every root node carries ``mesh_origin_z`` ("top"|"bottom"),
  ``render_offset`` ([0,0,-137] here) and ``render_offset_basis`` (the criterion
  and the numbers behind it).  Criterion, computed from the data, not from a
  name: ``min(z of the root's direct site children) == -size_z`` within 5 mm.

``pos_source`` values
---------------------
``"template"``    offset came from xcmp ArrangementTemplate.PositionInParent
                  (+ grid index * SiteSpacing, + SiteOffsets).
``"adjustment"``  offset came from the site instance's ``Adjustment``
                  (never non-identity in the shipped 118 workspaces).
``"connector"``   offset came from the xcon ``PositionInParent`` (child
                  component inside a site frame).
``"connector_default"``  same, but the instance had no usable
                  ``ConnectorTemplateGuid`` and the connector was picked from the
                  site's default list.
``"worktable"``   the root worktable's own ``Position_in_parent`` was used.
``"none"``        no position data at this level; ``local_pos`` is [0,0,0] and
                  that is reported, not silently invented.

Every node also carries ``pos_source_class`` in the closed set
``template|adjustment|none`` so consumers that only know the original three
values can branch safely: ``template``->``template``, ``adjustment``->
``adjustment``, everything else (``connector``, ``connector_default``,
``worktable``, ``none``)->``none`` (meaning: no offset at the *template or
adjustment* layer; the extended ``pos_source`` still says what really happened).
The mapping is written to ``meta.pos_source_class_map``.

CLI
---
    python core\\worktable.py <xwsp path|auto> <out.json> [--expand-defaults]
                             [--no-shell] [--indent N]
    python core\\worktable.py audit [out.json]        # template-level diagnostics
    python core\\worktable.py overlap <product.json> [--top N] [--include-sites]

``auto`` scores the workspaces from data, not from a guessed name: a workspace
named ``RuntimeWorkspace`` wins; among equals the newest file mtime wins (the
live one is rewritten by the runtime); the number of filled ``LabwareName``
entries is used as the final tie-break.  The winning reason is recorded in the
output under ``meta.auto_choice``.

``audit`` walks ``Components/*.xcmp`` as raw XML (the store view collapses
duplicate ``InternalID``s, see below) and reports every ``ArrangementTemplate``
whose ``SiteOffsets`` entry count differs from ``SitesInX*SitesInY*SitesInZ``,
plus the duplicate-``InternalID`` groups that make the store view ambiguous.

``overlap`` reads a product JSON and lists AABB interpenetrations between
non-ancestor **components** (ancestor/descendant pairs are excluded; site nodes
are wireframes and are skipped unless ``--include-sites`` is given), sorted by
``intersection volume / smaller box volume``.  The same computation runs during
a build and its top 10 pairs land in ``meta.overlaps_top``.
"""

from __future__ import annotations

import datetime
import glob
import json
import math
import os
import sys
import xml.etree.ElementTree as ET

try:                                        # 作为包导入（正常用法）
    from . import paths
except ImportError:                         # 直接 python core/worktable.py 运行
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import paths                             # type: ignore

NS = 'http://www.tecan.com/TSCC/VisionX/VX/DataStore/VxData'
#: 工作台数据根目录的**默认值快照**（环境变量 ``FLUENT_WORKTABLE``）；
#: 取路径请用 :func:`data_root`，它在缺失时给中文提示。
DEFAULT_ROOT = paths.worktable_root(must_exist=False)
ZERO_GUID = '00000000-0000-0000-0000-000000000000'

# ----------------------------------------------------------------------------
# tiny XML helpers (namespace agnostic)
# ----------------------------------------------------------------------------


def tag(e):
    return e.tag.split('}')[-1]


def child(e, name):
    if e is None:
        return None
    for k in e:
        if tag(k) == name:
            return k
    return None


def children(e, name):
    if e is None:
        return []
    return [k for k in e if tag(k) == name]


def text(e, name, default=None):
    k = child(e, name)
    if k is None:
        return default
    return (k.text or '').strip()


def descendant(e, name):
    if e is None:
        return None
    for k in e.iter():
        if tag(k) == name:
            return k
    return None


def fnum(s, default=None):
    if s is None:
        return default
    try:
        return float(s)
    except (TypeError, ValueError):
        return default


def vec3(e, default=None):
    """<X>/<Y>/<Z> triple, or default when element is missing."""
    if e is None:
        return default if default is not None else (0.0, 0.0, 0.0)
    return (fnum(text(e, 'X'), 0.0), fnum(text(e, 'Y'), 0.0), fnum(text(e, 'Z'), 0.0))


def mat3(e):
    """orientation/Matrix/Mat/ArrayOfdouble[3]/double -> 3x3 tuple, or None."""
    if e is None:
        return None
    mat = child(e, 'Matrix') if tag(e) != 'Matrix' else e
    if mat is None:
        return None
    mm = child(mat, 'Mat')
    if mm is None:
        return None
    rows = []
    for r in children(mm, 'ArrayOfdouble'):
        rows.append(tuple(fnum((d.text or '').strip(), 0.0) for d in children(r, 'double')))
    if len(rows) != 3 or any(len(r) != 3 for r in rows):
        return None
    return tuple(rows)


IDENTITY3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def is_identity3(m, eps=1e-9):
    if m is None:
        return True
    for r in range(3):
        for c in range(3):
            if abs(m[r][c] - IDENTITY3[r][c]) > eps:
                return False
    return True


def is_zero3(v, eps=1e-9):
    return all(abs(x) <= eps for x in v)


# ----------------------------------------------------------------------------
# 4x4 matrix helpers (column-vector convention)
# ----------------------------------------------------------------------------


def mat_mul(a, b):
    out = []
    for r in range(4):
        row = []
        ar = a[r]
        for c in range(4):
            row.append(ar[0] * b[0][c] + ar[1] * b[1][c] + ar[2] * b[2][c] + ar[3] * b[3][c])
        out.append(tuple(row))
    return tuple(out)


def mat_from(pos, rot3):
    """Translation * rotation (rotation about the parent origin)."""
    r = rot3 if rot3 is not None else IDENTITY3
    return ((r[0][0], r[0][1], r[0][2], pos[0]),
            (r[1][0], r[1][1], r[1][2], pos[1]),
            (r[2][0], r[2][1], r[2][2], pos[2]),
            (0.0, 0.0, 0.0, 1.0))


def mat_apply(m, p):
    return (m[0][0] * p[0] + m[0][1] * p[1] + m[0][2] * p[2] + m[0][3],
            m[1][0] * p[0] + m[1][1] * p[1] + m[1][2] * p[2] + m[1][3],
            m[2][0] * p[0] + m[2][1] * p[1] + m[2][2] * p[2] + m[2][3])


def mat_round(m, nd=6):
    return tuple(tuple(0.0 if abs(v) < 5e-13 else round(v, nd) for v in row) for row in m)


def rot_z_deg(m):
    a = math.degrees(math.atan2(m[1][0], m[0][0]))
    a = round(a * 2.0) / 2.0
    a = a % 360.0
    return 0.0 if abs(a - 360.0) < 1e-9 else a


# ----------------------------------------------------------------------------
# data root / paths
# ----------------------------------------------------------------------------


def data_root():
    """工作台数据根目录。

    优先级：``VX_WORKTABLE_ROOT``（本模块的历史变量）→
    ``FLUENT_WORKTABLE``（:mod:`core.paths` 的正式变量）→ 内置默认值。
    目录不存在时抛 ``paths.PathConfigError``（一行中文提示，不带堆栈）。
    """
    return (os.environ.get('VX_WORKTABLE_ROOT')
            or paths.worktable_root())


class Store(object):
    """File-index + parse cache for one VxData Worktable directory."""

    def __init__(self, root=None):
        self.root = root or data_root()
        self._comp_index = None
        self._site_index = None
        self._conn_index = None      # guid -> Connector
        self._site_conn_index = None  # site guid -> [Connector]
        self._comps = {}
        self._sites = {}
        self._conns = {}
        self.statistics = {
            'component_loads': 0,
            'site_loads': 0,
            'connector_loads': 0,
            'missing_component': 0,
            'missing_site': 0,
            'missing_connector': 0,
            'mesh_files_present': 0,
            'mesh_files_missing': 0,
            # position_fallbacks = position_fallbacks_template
            #                    + position_fallbacks_connector
            # (kept for compatibility; the two sub-counters say which layer
            # actually fell back, the total alone was ambiguous -- P2-4)
            'position_fallbacks': 0,
            'position_fallbacks_template': 0,
            'position_fallbacks_connector': 0,
            # stale Arrangement/TemplateID recovered by site-guid signature:
            # counted separately, it is a *recovery*, not a missing layer
            'position_stale_fallback': 0,
            'position_stale_tie': 0,
            'arrangement_ambiguous': 0,
            # duplicate-InternalID resolution (P1-5): per-site copy selection by
            # BaseTemplateGuid; unresolved keeps the old last-wins template
            'arrangement_copy_resolved': 0,
            'arrangement_copy_unresolved': 0,
        }

    # -- indexes -----------------------------------------------------------
    def _index(self, sub, ext):
        d = os.path.join(self.root, sub)
        out = {}
        for p in glob.glob(os.path.join(d, '*' + ext)):
            out[os.path.basename(p)[:-len(ext)].lower()] = p
        return out

    @property
    def components(self):
        if self._comp_index is None:
            self._comp_index = self._index('Components', '.xcmp')
        return self._comp_index

    @property
    def sites(self):
        if self._site_index is None:
            self._site_index = self._index('Sites', '.xsit')
        return self._site_index

    def mesh_path(self, guid):
        if not guid:
            return None
        p = os.path.join(self.root, 'Meshes', guid.lower() + '.xmsh')
        return p if os.path.exists(p) else None

    # -- connectors --------------------------------------------------------
    def _build_connector_index(self):
        idx, by_site = {}, {}
        for p in glob.glob(os.path.join(self.root, 'Connectors', '*.xcon')):
            c = self._parse_connector_file(p)
            if c is None:
                continue
            idx[c.guid.lower()] = c
            if c.site_guid:
                by_site.setdefault(c.site_guid.lower(), []).append(c)
        self._conn_index = idx
        self._site_conn_index = by_site

    def _parse_connector_file(self, path):
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError:
            return None
        ct = descendant(root, 'ConnectorTemplate')
        if ct is None:
            return None
        return Connector(
            guid=(text(ct, 'GUID') or ZERO_GUID),
            component_guid=(text(ct, 'ComponentGuid') or ZERO_GUID),
            site_guid=(text(ct, 'SiteGuid') or ZERO_GUID),
            is_default=(text(ct, 'IsDefaultConnector') == 'true'),
            position=vec3(child(ct, 'PositionInParent')),
            orientation=(mat3(child(ct, 'Orientation')) or IDENTITY3),
            path=path,
        )

    def load_connector(self, guid):
        if not guid or guid.lower() in (ZERO_GUID, ''):
            return None
        if self._conn_index is None:
            self._build_connector_index()
        c = self._conn_index.get(guid.lower())
        if c is not None:
            self.statistics['connector_loads'] += 1
        return c

    def connectors_for_site(self, site_guid):
        """All connector templates bound to a site template (xsit)."""
        if not site_guid:
            return []
        if self._site_conn_index is None:
            self._build_connector_index()
        return self._site_conn_index.get(site_guid.lower(), [])

    # -- components --------------------------------------------------------
    def load_component(self, guid):
        key = (guid or '').lower()
        if key in self._comps:
            return self._comps[key]
        path = self.components.get(key)
        comp = None
        if path:
            comp = self._parse_component_file(path, key)
        self._comps[key] = comp
        if comp is None:
            self.statistics['missing_component'] += 1
        else:
            self.statistics['component_loads'] += 1
        return comp

    def _parse_component_file(self, path, guid):
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError:
            return None
        payload = child(root, 'Payload')
        pdata = child(payload, 'PayloadData') or child(root, 'PayloadData')
        wtc = child(pdata, 'WorktableComponent')
        clt = child(wtc, 'CarrierOrLabwareTemplate')
        if clt is None:
            return None

        mesh_guid = mesh_name = None
        mesh_refs = []
        for ref in children(payload, 'Reference'):
            if text(ref, 'TypeId') == 'WorktableMesh':
                g = text(ref, 'Guid')
                mesh_refs.append({'guid': g, 'name': text(ref, 'ObjectName')})
                if mesh_guid is None:
                    mesh_guid = g
                    mesh_name = text(ref, 'ObjectName')
        child_component_refs = [
            {'guid': text(r, 'Guid'), 'name': text(r, 'ObjectName')}
            for r in children(payload, 'Reference')
            if text(r, 'TypeId') == 'WorktableComponent'
        ]

        arrangements = {}
        arrangement_copies = {}
        arrangement_groups = {}
        arrs = child(clt, 'Arrangements')
        for at in children(arrs, 'ArrangementTemplate'):
            t = ArrangementTemplate(
                internal_id=(text(at, 'InternalID') or ''),
                position=vec3(child(at, 'PositionInParent')),
                sites_in=(
                    int(fnum(text(at, 'SitesInX'), 1) or 1),
                    int(fnum(text(at, 'SitesInY'), 1) or 1),
                    int(fnum(text(at, 'SitesInZ'), 1) or 1),
                ),
                spacing=(fnum(text(at, 'SiteSpacingInX'), 0.0),
                         fnum(text(at, 'SiteSpacingInY'), 0.0),
                         fnum(text(at, 'SiteSpacingInZ'), 0.0)),
                site_guids={int(fnum(text(kv, 'Key'), 0) or 0): (text(kv, 'Value') or '')
                            for kv in children(child(at, 'SiteTemplateIdentifiers'), 'KeyValueOfintguid')},
                site_offsets={int(fnum(text(kv, 'Key'), 0) or 0): vec3(child(kv, 'Value'))
                              for kv in children(child(at, 'SiteOffsets'), 'KeyValueOfintVector3DOWqAvU1B')},
                create_children=(text(at, 'CreateChildrenComponents') == 'true'),
                render_my_children=(text(at, 'RenderMyChildren') == 'true'),
                path=path,
            )
            arrangements[t.internal_id.lower()] = t
            k = t.internal_id.lower()
            arrangement_copies[k] = arrangement_copies.get(k, 0) + 1
            arrangement_groups.setdefault(k, []).append(t)

        dims = vec3(child(clt, 'Dimension'))
        # ---- proxy 网格 ----
        # 有些组件模板在软件数据库里**根本没有 WorktableMesh**（MCA96 枪头盒就是这样：
        # 只有 WorktableConnector + 五个面贴图 WorktableTexture）。这些件在场景里没有
        # 几何，96 通道取枪头等于从空气里取。tools/make_proxy_mesh.py 按 .xcmp 的
        # Dimension + 枪头阵列生成了**参数化替代几何**，注册在
        # assets/meshes/_proxy.json 里；这里把 mesh_guid 补成组件 guid 本身，
        # 并打上 mesh_proxy 标记（绝不是"软件本体网格"）。
        proxy_reason = None
        if mesh_guid is None:
            ent = _proxy_registry().get((text(clt, 'GUID') or guid).lower())
            if ent is None:
                ent = _proxy_registry().get((guid or '').lower())
            if ent and not ent.get('bin_present') is False:
                mesh_guid = ent.get('component_guid') or guid
                mesh_name = 'PROXY %s' % (ent.get('template_name') or ent.get('component_name') or '')
                proxy_reason = ent.get('reason')
        return Component(
            guid=(text(clt, 'GUID') or guid),
            name=(text(clt, 'Name') or text(payload, 'ObjectName') or ''),
            object_name=(text(payload, 'ObjectName') or ''),
            dimension=dims,
            mesh_guid=mesh_guid,
            mesh_name=mesh_name,
            mesh_proxy=bool(proxy_reason),
            mesh_proxy_reason=proxy_reason,
            renderer=text(clt, 'Renderer'),
            footprint=text(clt, 'FootPrint'),
            functional_group=text(clt, 'FunctionalGroup'),
            render_my_children=(text(clt, 'RenderMyChildren') == 'true'),
            is_transparent=(text(clt, 'IsTransparent') == 'true'),
            is_lid=(text(clt, 'IsLid') == 'true'),
            preferred_level=int(fnum(text(clt, 'PreferredLevel'), -1) or -1),
            mesh_refs=mesh_refs,
            component_refs=child_component_refs,
            arrangements=arrangements,
            arrangement_copies=arrangement_copies,
            arrangement_groups=arrangement_groups,
            path=path,
        )

    # -- sites -------------------------------------------------------------
    def load_site(self, guid):
        key = (guid or '').lower()
        if key in self._sites:
            return self._sites[key]
        path = self.sites.get(key)
        site = self._parse_site_file(path, key) if path else None
        self._sites[key] = site
        if site is None:
            self.statistics['missing_site'] += 1
        else:
            self.statistics['site_loads'] += 1
        return site

    def _parse_site_file(self, path, guid):
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError:
            return None
        payload = child(root, 'Payload')
        pdata = child(payload, 'PayloadData') or child(root, 'PayloadData')
        wst = child(pdata, 'WorktableSite')
        st = child(wst, 'SiteTemplate')
        if st is None:
            return None
        acc = child(st, 'AcceptedBoundingBox')
        return Site(
            guid=(text(st, 'GUID') or guid),
            type_name=(text(st, 'TypeName') or ''),
            dimension=vec3(child(st, 'Dimension')),
            orientation=(mat3(child(st, 'Orientation')) or IDENTITY3),
            location_group=(text(st, 'LocationGroupName') or ''),
            renderer=(text(st, 'Renderer') or None),
            allows_lid_or_insert=(text(st, 'AllowsLidOrInsert') == 'true'),
            ignore_orientation_offset=(text(st, 'IgnoreOrientationOffset') == 'true'),
            accepted_bbox=(vec3(child(acc, '_dimension')) if acc is not None else None),
            path=path,
        )


# ----------------------------------------------------------------------------
# model objects
# ----------------------------------------------------------------------------


class ArrangementTemplate(object):
    __slots__ = ('internal_id', 'position', 'sites_in', 'spacing', 'site_guids',
                 'site_offsets', 'create_children', 'render_my_children', 'path')

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)

    def grid_offset(self, key):
        """Offset of slot ``key`` in the SitesIn[X/Y/Z] array.

        Order **as implemented**: Z varies fastest, then Y, then X
        (``iz = key % sz; iy = (key // sz) % sy; ix = key // sz // sy``).
        The older prose formula ``key=(z*Sx+x)*Sy+y`` (Y fastest) does not
        match this code; both coincide while no arrangement has ``Sy>1 and
        Sz>1`` -- true for the whole shipped store (all 32 ``Sz>1`` templates
        have ``Sx=Sy=1``), so the choice has no effect on current output.
        Note that the *evidence* for the Y-fastest claim in the findings
        document does not survive a bit-exact recomputation (see
        ``probe/FIX_placement.md`` §3); what is actually pinned by the data is
        the ``SiteOffsets`` block structure of ``24 Eppendorf Adapter``.
        """
        sx, sy, sz = self.sites_in
        sy = sy or 1
        sz = sz or 1
        key = max(0, int(key))
        iz = key % sz
        rest = key // sz
        iy = rest % sy
        ix = rest // sy
        return (ix * self.spacing[0], iy * self.spacing[1], iz * self.spacing[2],
                ix, iy, iz)

    def slot_guid(self, key):
        g = self.site_guids.get(key)
        if g:
            return g
        if self.site_guids:
            return self.site_guids[sorted(self.site_guids)[0]]
        return None

    def slot_offset(self, key):
        return self.site_offsets.get(key, (0.0, 0.0, 0.0))


class Component(object):
    __slots__ = ('guid', 'name', 'object_name', 'dimension', 'mesh_guid', 'mesh_name',
                 'renderer', 'footprint', 'functional_group', 'render_my_children',
                 'is_transparent', 'is_lid', 'preferred_level', 'mesh_refs',
                 'component_refs', 'arrangements', 'arrangement_copies',
                 'arrangement_groups', 'path', 'mesh_proxy', 'mesh_proxy_reason')

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


class Site(object):
    __slots__ = ('guid', 'type_name', 'dimension', 'orientation', 'location_group',
                 'renderer', 'allows_lid_or_insert', 'ignore_orientation_offset',
                 'accepted_bbox', 'path')

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


class Connector(object):
    __slots__ = ('guid', 'component_guid', 'site_guid', 'is_default', 'position',
                 'orientation', 'path')

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


# ----------------------------------------------------------------------------
# public loaders
# ----------------------------------------------------------------------------

_STORE = None

_PROXY_CACHE = {}


def _proxy_registry():
    """assets/meshes/_proxy.json -> {component_guid: entry}（proxy 网格注册表）。

    由 tools/make_proxy_mesh.py 生成。没有这个文件时返回空表 —— 场景里就没有
    那几件耗材的几何，与以前完全一致（不静默假设）。
    """
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))), 'assets', 'meshes', '_proxy.json')
    if path in _PROXY_CACHE:
        return _PROXY_CACHE[path]
    reg = {}
    if os.path.exists(path):
        try:
            reg = dict((k.lower(), v) for k, v in
                       (json.load(open(path, encoding='utf-8')).get('proxies') or {}).items())
        except Exception:
            reg = {}
    _PROXY_CACHE[path] = reg
    return reg


def store(root=None):
    """Process-wide default store (keeps caches warm between calls)."""
    global _STORE
    if _STORE is None or (root and _STORE.root != root):
        _STORE = Store(root)
    return _STORE


def load_component(guid, st=None):
    """Parse Components/<guid>.xcmp -> Component (or None if absent)."""
    return (st or store()).load_component(guid)


def load_site(guid, st=None):
    """Parse Sites/<guid>.xsit -> Site (or None if absent)."""
    return (st or store()).load_site(guid)


def load_connector(guid, st=None):
    """Parse Connectors/<guid>.xcon -> Connector (or None if absent)."""
    return (st or store()).load_connector(guid)


# ----------------------------------------------------------------------------
# workspace profiling / auto selection
# ----------------------------------------------------------------------------

_RUNTIME_HINT = ('runtimeworkspace',)


def _labware_count(root_el):
    n = 0
    for ln in root_el.iter():
        if tag(ln) != 'LabwareName':
            continue
        for kv in ln.iter():
            if tag(kv) == 'Value' and (kv.text or '').strip():
                n += 1
                break
    return n


def profile_workspace(path):
    """Cheap metadata used by ``auto``: name, labware count, mtime, occupied sites."""
    root = ET.parse(path).getroot()
    payload = child(root, 'Payload')
    name = text(payload, 'ObjectName') or ''
    cc = 0
    for e in root.iter():
        if tag(e) == 'ConnectedComponent' and len(e):
            cc += 1
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = 0.0
    return {
        'path': path,
        'file': os.path.basename(path),
        'name': name,
        'labware_names': _labware_count(root),
        'occupied_sites': cc,
        'mtime': mtime,
        'is_runtime_named': any(h in name.lower() for h in _RUNTIME_HINT),
    }


def pick_auto_workspace(st=None):
    """Choose the workspace that reflects the current simulated worktable.

    Data-only rule (documented, reproducible):
      1. prefer the workspace whose Payload/ObjectName is ``RuntimeWorkspace``
         (that is the one the runtime keeps live);
      2. then newest file modification time (the runtime rewrites the live
         workspace; archived/user workspaces keep an older stamp);
      3. then most filled ``LabwareName`` entries (structurally richest).

    Returns (path, reason, profiles_sorted).
    """
    st = st or store()
    paths = sorted(glob.glob(os.path.join(st.root, 'Workspaces', '*.xwsp')))
    if not paths:
        raise FileNotFoundError('no .xwsp under ' + os.path.join(st.root, 'Workspaces'))
    profiles = [profile_workspace(p) for p in paths]
    profiles.sort(key=lambda p: (p['is_runtime_named'], p['mtime'], p['labware_names']),
                  reverse=True)
    best = profiles[0]
    reasons = []
    if best['is_runtime_named']:
        reasons.append('Payload/ObjectName=%r' % best['name'])
    newest = max(profiles, key=lambda p: p['mtime'])
    if newest['path'] == best['path']:
        reasons.append('newest mtime=%s' % _iso(best['mtime']))
    reasons.append('labware_names=%d occupied_sites=%d'
                   % (best['labware_names'], best['occupied_sites']))
    return best['path'], '; '.join(reasons), profiles


def _iso(ts):
    try:
        return datetime.datetime.fromtimestamp(ts).isoformat(timespec='seconds')
    except (OverflowError, OSError, ValueError):
        return str(ts)


# ----------------------------------------------------------------------------
# classification / diagnostics helpers
# ----------------------------------------------------------------------------

#: how the extended ``pos_source`` values collapse onto the three canonical ones
POS_SOURCE_CLASS_MAP = {
    'template': 'template',
    'adjustment': 'adjustment',
    'connector': 'none',
    'connector_default': 'none',
    'worktable': 'none',
    'none': 'none',
}

RENDER_OFFSET_TOL_MM = 5.0


def pos_source_class(src):
    """Collapse an extended ``pos_source`` onto ``template|adjustment|none``."""
    return POS_SOURCE_CLASS_MAP.get(src or 'none', 'none')


def root_render_offset(size, child_site_z, tol=RENDER_OFFSET_TOL_MM):
    """Where does the root mesh's local origin sit -- decided from the data.

    Criterion (no name matching, no hard-coded template guid): the *direct*
    site children of the root frame carry the frame's own geometry.  In the
    shipped 1080 base unit the deck-grid slots sit at ``z ~ -4`` and the
    side/front/back-wall slots at ``z = -137``; ``-137`` is exactly
    ``-size_z``, i.e. the frame bottom face.  So when
    ``min(child site z) == -size_z`` (within ``tol``) the mesh origin is on the
    **top** face and a renderer must shift the node by that z.

    Returns ``{'mesh_origin_z', 'render_offset', 'basis'}``.
    """
    basis = {
        'criterion': 'min(z of direct child site nodes) == -size_z within %s mm'
                     % _n(tol),
        'size': [round(v, 6) for v in size] if size else None,
        'child_site_count': len(child_site_z),
        'min_child_site_z': None,
        'child_site_z_histogram': {},
        'holds': False,
        'source': 'workspace sites of the root Frame (ArrangementTemplate.'
                  'PositionInParent), not the mesh file',
    }
    hist = {}
    for z in child_site_z:
        k = _n(round(z, 3))
        hist[k] = hist.get(k, 0) + 1
    basis['child_site_z_histogram'] = dict(sorted(hist.items(), key=lambda kv: float(kv[0])))
    if not child_site_z:
        return {'mesh_origin_z': 'bottom', 'render_offset': [0.0, 0.0, 0.0],
                'basis': basis}
    zmin = min(child_site_z)
    basis['min_child_site_z'] = round(zmin, 6)
    # --- sign check: which of {-size_z, 0, +size_z} is consistent? ----------
    # Two independent tests, both read off the data:
    #   a) the wall sites (the ones at min z) must sit exactly on the shifted
    #      box's bottom face (they are the frame's own bottom row);
    #   b) every direct site child must fall inside the shifted box.
    # A sign is "determined" only when exactly one candidate passes both.
    if size:
        sign_check = []
        for label, off in (('-size_z', -size[2]), ('zero', 0.0), ('+size_z', size[2])):
            bottom = 0.0 + off
            top = size[2] + off
            wall_gap = abs(zmin - bottom)
            inside = sum(1 for z in child_site_z
                         if bottom - 1e-9 <= z <= top + 1e-9)
            sign_check.append({
                'offset_z': round(off, 6),
                'wall_site_to_box_bottom_mm': round(wall_gap, 6),
                'sites_inside_box': inside,
                'sites_total': len(child_site_z),
            })
        passing = [c for c in sign_check
                   if c['wall_site_to_box_bottom_mm'] <= 1e-6
                   and c['sites_inside_box'] == c['sites_total']]
        basis['sign_check'] = sign_check
        basis['sign_determined'] = (len(passing) == 1)
        basis['sign_passing_candidates'] = [c['offset_z'] for c in passing]
        basis['sign_criterion'] = (
            'offset is determined when exactly one candidate makes the wall sites '
            'sit on the shifted box bottom (0 mm) AND keeps all direct site '
            'children inside the shifted box; otherwise the sign stays undecided '
            'and render_offset keeps the -size_z reading')
        if len(passing) == 1:
            basis['sign_note'] = (
                'sign fixed: only offset_z=%s satisfies both tests (wall sites '
                '0 mm from the shifted box bottom, all %d direct site children '
                'inside the box)' % (passing[0]['offset_z'], len(child_site_z)))
        else:
            basis['sign_note'] = (
                'sign NOT decided by the data (%d candidates pass): render_offset '
                'keeps -size_z because the wall sites sit at z=%s, exactly '
                '-size_z, i.e. the frame height equals the wall row offset'
                % (len(passing), _n(zmin)))
    if size and abs(zmin) > 1e-9 and abs(zmin + size[2]) <= tol:
        basis['holds'] = True
        return {'mesh_origin_z': 'top',
                'render_offset': [0.0, 0.0, round(zmin, 6)],
                'basis': basis}
    return {'mesh_origin_z': 'bottom', 'render_offset': [0.0, 0.0, 0.0],
            'basis': basis}


def _node_aabb(n):
    size = n.get('size')
    m = n.get('matrix')
    if not size or not m:
        return None
    pts = [mat_apply(m, (x, y, z))
           for x in (0.0, size[0]) for y in (0.0, size[1]) for z in (0.0, size[2])]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    return lo, hi


def _boxes(nodes, kinds):
    out = []

    def visit(n, _p):
        if kinds is not None and n.get('kind') not in kinds:
            return
        bb = _node_aabb(n)
        if bb is None:
            return
        lo, hi = bb
        vol = (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2])
        if vol <= 0.0:
            return
        out.append((n, lo, hi, vol))

    _walk(nodes, visit)
    return out


OVERLAP_KINDS = ('worktable', 'component', 'component_candidate')


def overlaps_of(nodes, top=10, include_sites=False, min_ratio=0.0,
                include_nested=False):
    """AABB interpenetration between non-ancestor nodes, worst first.

    ``ratio = intersection volume / volume of the smaller box``.  Pairs where
    one node is an ancestor of the other (uid prefix) are skipped: those are
    the legitimate "carrier holds labware / nest holds tips" nestings
    (``include_nested=True`` keeps them, which reproduces the naive count).
    Site nodes are wireframes (``size`` of a slot, no mesh) and are skipped
    unless ``include_sites`` -- including them makes every correctly occupied
    slot a ratio-1.0 pair.
    """
    kinds = set(OVERLAP_KINDS)
    if include_sites:
        kinds.add('site')
    boxes = _boxes(nodes, kinds)
    rows = []
    for i in range(len(boxes)):
        ni, loi, hii, vi = boxes[i]
        ui = ni.get('uid') or ''
        for j in range(i + 1, len(boxes)):
            nj, loj, hij, vj = boxes[j]
            uj = nj.get('uid') or ''
            if not include_nested and ui and uj and (
                    ui.startswith(uj + '/') or uj.startswith(ui + '/')):
                continue
            ix = min(hii[0], hij[0]) - max(loi[0], loj[0])
            if ix <= 0.0:
                continue
            iy = min(hii[1], hij[1]) - max(loi[1], loj[1])
            if iy <= 0.0:
                continue
            iz = min(hii[2], hij[2]) - max(loi[2], loj[2])
            if iz <= 0.0:
                continue
            inter = ix * iy * iz
            ratio = inter / min(vi, vj)
            if ratio <= min_ratio:
                continue
            rows.append({
                'ratio': round(ratio, 4),
                'intersection_mm3': round(inter, 1),
                'a': {'uid': ui, 'name': ni.get('name'), 'kind': ni.get('kind')},
                'b': {'uid': uj, 'name': nj.get('name'), 'kind': nj.get('kind')},
            })
    rows.sort(key=lambda r: -r['ratio'])
    return rows[:top]


# ----------------------------------------------------------------------------
# the resolver
# ----------------------------------------------------------------------------


def _evidence_node(path, fields):
    return {'file': path, 'fields': fields}


def resolve_workspace(path, st=None, expand_defaults=False, include_shell=True,
                      with_stats=False):
    """Expand a workspace instance tree into absolute-matrix nodes.

    Returns a **list of node dicts** (one root per worktable; normally exactly
    one), unless ``with_stats=True`` in which case ``(nodes, stats)`` is
    returned.  Each node is::

        {id, uid, name, kind, template_guid, component_guid, mesh_guid,
         mesh_name, matrix: [[..4x4..]], local_pos: [x,y,z], size: [x,y,z],
         pos_source, pos_source_class, occupied, rot_z_deg, site_index,
         grid_index, site_offset (site only), parent_uid, depth,
         labware: {...}|None, evidence: {...}, children: [...]}

    Roots additionally carry ``mesh_origin_z`` / ``render_offset`` /
    ``render_offset_basis``; sites whose arrangement came from the stale
    TemplateID recovery carry ``position_stale_fallback`` /
    ``position_stale_candidates`` / ``position_stale_tie``; sites sitting on an
    arrangement whose InternalID is duplicated in the component carry
    ``arrangement_candidates`` (int).

    ``matrix`` is absolute (parent chain already multiplied); ``local_pos`` is
    the translation applied at this node in its parent's frame.  Empty sites are
    kept with ``occupied=False``.
    """
    st = st or store()
    root_el = ET.parse(path).getroot()
    payload = child(root_el, 'Payload')
    ws_name = text(payload, 'ObjectName') or os.path.basename(path)
    ws_el = descendant(root_el, 'WorktableWorkspace')
    container, container_name = None, None
    if ws_el is not None:
        for cand in ('RuntimeWorkspace', 'Workspace'):
            c = child(ws_el, cand)
            if c is not None and child(c, 'Worktables') is not None:
                container, container_name = c, cand
                break
        if container is None:  # tolerate other container names
            for c in ws_el:
                if child(c, 'Worktables') is not None:
                    container, container_name = c, tag(c)
                    break
    worktables = child(container, 'Worktables') if container is not None else None

    nodes = []
    shell = []
    idx = {'n': 0}
    for kvt in children(worktables, 'KeyValueOfstringWorktable1z8Zwvmi'):
        wt = child(kvt, 'Value')
        if wt is None:
            continue
        wt_key = text(kvt, 'Key') or ''
        pip = child(wt, 'Position_x0020_in_x0020_parent')
        wt_pos = vec3(child(pip, 'origin'))
        wt_rot = mat3(child(pip, 'orientation')) or IDENTITY3
        m_wt = mat_from(wt_pos, wt_rot)
        src = 'worktable' if (not is_zero3(wt_pos) or not is_identity3(wt_rot)) else 'none'

        frame = child(wt, 'Frame')
        if frame is None:
            continue
        frame_guid = text(frame, 'CarrierOrLabwareTemplateGUID') or ''
        frame_comp = st.load_component(frame_guid)
        frame_id = text(frame, 'InternalID') or 'worktable'

        node = {
            'id': frame_id,
            'uid': 'wt:%s' % wt_key,
            'name': (frame_comp.name if frame_comp else (ws_name + ' frame')),
            'kind': 'worktable',
            'template_guid': frame_guid,
            'component_guid': frame_guid,
            'mesh_guid': frame_comp.mesh_guid if frame_comp else None,
            'mesh_name': frame_comp.mesh_name if frame_comp else None,
            'matrix': mat_round(m_wt),
            'local_pos': [round(v, 6) for v in wt_pos],
            'size': list(frame_comp.dimension) if frame_comp else None,
            'pos_source': src,
            'occupied': True,
            'rot_z_deg': rot_z_deg(m_wt),
            'site_index': None,
            'grid_index': None,
            'parent_uid': None,
            'depth': 0,
            'labware': None,
            'worktable': {
                'key': wt_key,
                'name': text(wt, 'Name'),
                'labware_name': _labware_of(frame) and _labware_of(frame).get('name'),
                'orientation_to_master': text(wt, 'OrientationToMaster'),
                'reference_point': list(vec3(child(wt, 'Reference_x0020_Point'))),
                'position_in_parent_origin': list(wt_pos),
                'position_in_parent_identity': is_identity3(wt_rot),
            },
            'evidence': _evidence_node(path, {
                'matrix': 'WorktableWorkspace/RuntimeWorkspace/Worktables/'
                          'KeyValueOfstringWorktable1z8Zwvmi/Value/'
                          'Position_x0020_in_x0020_parent (orientation+origin)',
                'size': 'Components/%s.xcmp PayloadData/WorktableComponent/'
                        'CarrierOrLabwareTemplate/Dimension' % frame_guid,
                'mesh': 'Components/%s.xcmp Payload/Reference[TypeId=WorktableMesh]' % frame_guid,
            }),
            'children': [],
        }
        if frame_comp is None:
            node['evidence']['warning'] = 'frame component %s not found' % frame_guid

        node['children'] = _expand_container(
            st, frame, frame_comp, m_wt, node['uid'], 1, idx,
            shell, path, expand_defaults)

        # ---- mesh local origin / render offset (data, not a name match) ----
        # The root node keeps the raw identity matrix, so its own box is
        # z 0..size_z; the frame's own sites say the mesh actually hangs below
        # z=0 (deck slots ~ -4, walls exactly -size_z).  Publish the correction
        # as a field instead of letting every renderer re-derive it.
        child_site_z = [c['local_pos'][2] for c in node['children']
                        if c.get('kind') == 'site' and c.get('local_pos')]
        ro = root_render_offset(node.get('size'), child_site_z)
        node['mesh_origin_z'] = ro['mesh_origin_z']
        node['render_offset'] = ro['render_offset']
        node['render_offset_basis'] = ro['basis']
        node['pos_source_class'] = pos_source_class(node['pos_source'])
        node['evidence']['mesh_origin'] = (
            'derived from this workspace: %s direct site children of the root '
            'Frame, z histogram %s; min z = %s == -size_z (%s) within %s mm '
            '-> mesh local origin is the %s face, render_offset %s '
            '(the .xmsh/.obj vertices themselves are not re-read here)'
            % (ro['basis']['child_site_count'],
               ro['basis']['child_site_z_histogram'],
               _n(ro['basis']['min_child_site_z']),
               _n(-node['size'][2]) if node.get('size') else '?',
               _n(RENDER_OFFSET_TOL_MM), ro['mesh_origin_z'], ro['render_offset']))
        node['evidence']['render_offset'] = (
            'worktable.py:root_render_offset -- criterion "%s"; holds=%s'
            % (ro['basis']['criterion'], ro['basis']['holds']))
        nodes.append(node)

    stats = _tree_stats(nodes)
    stats['shell_candidates'] = shell
    stats['picker'] = {
        'workspace': path,
        'workspace_name': ws_name,
        'workspace_container': container_name,
        'nodes_emitted': idx['n'],
    }
    if with_stats:
        return nodes, stats
    return nodes


def _expand_container(st, container, comp, parent_matrix, parent_uid, depth, idx,
                      shell, ws_path, expand_defaults):
    """Expand <Arrangements> of a Frame or ConnectedComponent."""
    out = []
    arrangements = child(container, 'Arrangements')
    if arrangements is None:
        return out
    comp_guid = comp.guid if comp else None
    for arr in children(arrangements, 'Arrangement'):
        template_id = (text(arr, 'TemplateID') or '').lower()
        tmpl = comp.arrangements.get(template_id) if comp is not None else None
        matched_by = 'TemplateID' if tmpl is not None else None
        sites = child(arr, 'Sites')
        items = []
        for kvs in children(sites, 'KeyValueOfintSite1z8Zwvmi'):
            site_val = child(kvs, 'Value')
            if site_val is None:
                continue
            items.append((int(fnum(text(kvs, 'Key'), 0) or 0), site_val))
        stale = None
        if tmpl is None and items and comp is not None:
            # stale TemplateID (component template was re-saved after the
            # workspace was written): identify the arrangement by the site
            # templates its slots point at.  Every candidate with a non-zero
            # overlap is kept, and a tie is recorded instead of quietly taking
            # the first one (P2-4).
            sig = {(text(v, 'BaseTemplateGuid') or '').lower() for _, v in items}
            scored = []
            for cand in comp.arrangements.values():
                n = len(sig & {(g or '').lower() for g in cand.site_guids.values()})
                if n > 0:
                    scored.append((n, cand))
            scored.sort(key=lambda t: (-t[0], t[1].internal_id))
            if scored:
                top_n = scored[0][0]
                tied = [c for n, c in scored if n == top_n]
                tmpl = tied[0]
                matched_by = 'site-guid'
                stale = {
                    'candidates': [[n, c.internal_id] for n, c in scored],
                    'overlap_best': top_n,
                    'candidate_count': len(scored),
                    'tied': len(tied) > 1,
                    'selected': tied[0].internal_id,
                    'template_id_requested': template_id,
                }
        n_copies = 1
        if tmpl is not None and comp is not None:
            n_copies = comp.arrangement_copies.get(tmpl.internal_id.lower(), 1)
        dups = None
        if tmpl is not None and comp is not None and n_copies > 1:
            dups = comp.arrangement_groups.get(tmpl.internal_id.lower())
        for key, site_val in items:
            out.append(_expand_site(
                st, site_val, key, tmpl, template_id, parent_matrix, parent_uid,
                depth, idx, shell, ws_path, expand_defaults, comp_guid, matched_by,
                stale, n_copies, dups))
    return out


def _expand_site(st, site_val, key, tmpl, template_id, parent_matrix, parent_uid,
                 depth, idx, shell, ws_path, expand_defaults, comp_guid,
                 matched_by=None, stale=None, arrangement_copies=1, dups=None):
    idx['n'] += 1
    site_guid = (text(site_val, 'BaseTemplateGuid') or '').lower()
    site = st.load_site(site_guid)
    internal = text(site_val, 'InternalID') or ''
    uid = '%s/s%d' % (parent_uid, idx['n'])

    # ---- duplicate InternalID: pick the copy this site belongs to ---------
    # A component may hold several ArrangementTemplate elements with the same
    # InternalID but different geometry (38 components / 40 groups store-wide).
    # The workspace points at all of them through the same TemplateID, so the
    # only per-site key we have is the slot's own ``BaseTemplateGuid``: a copy
    # "owns" the site when that guid appears in its SiteTemplateIdentifiers.
    # Decisive measurement (probe/fixplacement_dupselect.py): for all 25
    # affected sites of wt_tree and all 10 of wt_full exactly ONE copy owns the
    # site, so the selection is deterministic.  0 or >1 hits keep the old
    # (dict, last-wins) behaviour and are reported instead of guessed.
    copy_selected = None
    copy_unresolved = None
    key_workspace = key
    if dups and len(dups) > 1:
        hits = [i for i, cand in enumerate(dups)
                if any((g or '').lower() == site_guid
                       for g in cand.site_guids.values())]
        if len(hits) == 1:
            cand = dups[hits[0]]
            keys = [k for k, g in cand.site_guids.items()
                    if (g or '').lower() == site_guid]
            use = key if key in keys else (keys[0] if len(keys) == 1 else None)
            if use is None:
                copy_unresolved = ('the owning copy maps %d slot keys to this '
                                   'site template and none of them is the '
                                   'workspace key %d' % (len(keys), key))
            else:
                tmpl = cand
                key = use
                copy_selected = hits[0]
                st.statistics['arrangement_copy_resolved'] += 1
        else:
            copy_unresolved = ('%d arrangement copies of InternalID=%s reference '
                               'site template %s'
                               % (len(hits), (tmpl.internal_id if tmpl else template_id),
                                  site_guid))
    if copy_unresolved is not None:
        st.statistics['arrangement_copy_unresolved'] += 1

    # ---- local offset of this slot -------------------------------------
    grid = (0.0, 0.0, 0.0, 0, 0, 0)
    slot = (0.0, 0.0, 0.0)
    pos = (0.0, 0.0, 0.0)
    pos_source = 'none'
    ev_pos = None
    if tmpl is not None:
        grid = tmpl.grid_offset(key)
        slot = tmpl.slot_offset(key)
        pos = (tmpl.position[0] + grid[0] + slot[0],
               tmpl.position[1] + grid[1] + slot[1],
               tmpl.position[2] + grid[2] + slot[2])
        pos_source = 'template'
        ev_pos = ('%s ArrangementTemplate[InternalID=%s] (matched by %s): '
                  'PositionInParent(%s,%s,%s)'
                  ' + grid[%d,%d,%d]*(%s,%s,%s) + SiteOffsets[%d]'
                  % (os.path.basename(tmpl.path), tmpl.internal_id, matched_by,
                     _n(tmpl.position[0]), _n(tmpl.position[1]), _n(tmpl.position[2]),
                     grid[3], grid[4], grid[5],
                     _n(tmpl.spacing[0]), _n(tmpl.spacing[1]), _n(tmpl.spacing[2]), key))
    elif tmpl is None:
        st.statistics['position_fallbacks'] += 1
        st.statistics['position_fallbacks_template'] += 1
    if stale is not None:
        st.statistics['position_stale_fallback'] += 1
        if stale['tied']:
            st.statistics['position_stale_tie'] += 1

    rot = IDENTITY3
    ev_rot = None
    if site is not None:
        ignore = (text(site_val, 'IgnoreOrientationOffset') == 'true') or site.ignore_orientation_offset
        if not ignore:
            rot = site.orientation
        ev_rot = ('Sites/%s.xsit SiteTemplate/Orientation (3x3 about Z), applied=%s'
                  % (site_guid, not ignore))

    m_site = mat_mul(parent_matrix, mat_from(pos, rot))

    # ---- per-instance Adjustment (nil/identity in all shipped workspaces) --
    adj_applied = False
    adj = child(site_val, 'Adjustment')
    if adj is not None and len(adj):
        a_pos = vec3(child(adj, 'origin'))
        a_rot = mat3(child(adj, 'orientation')) or IDENTITY3
        if not is_zero3(a_pos) or not is_identity3(a_rot):
            m_site = mat_mul(m_site, mat_from(a_pos, a_rot))
            pos_source = 'adjustment'
            adj_applied = True
            ev_pos = 'workspace site Adjustment/origin+orientation (%s)' % internal

    cc = child(site_val, 'ConnectedComponent')
    occupied = cc is not None and len(cc) > 0

    node = {
        'id': internal,
        'uid': uid,
        'name': (site.type_name or site_guid),
        'kind': 'site',
        'template_guid': site_guid,
        'component_guid': None,
        'mesh_guid': None,
        'mesh_name': site.renderer if site else None,
        'matrix': mat_round(m_site),
        'local_pos': [round(v, 6) for v in pos],
        'size': list(site.dimension) if site else None,
        'pos_source': pos_source,
        'pos_source_class': pos_source_class(pos_source),
        'occupied': bool(occupied),
        'rot_z_deg': rot_z_deg(m_site),
        'site_index': key,
        'grid_index': [grid[3], grid[4], grid[5]],
        # the raw per-slot absolute correction from
        # SiteOffsets/KeyValueOfintVector3DOWqAvU1B (0..480 mm across the
        # shipped store -- it is layout, not noise; see module docstring)
        'site_offset': [round(v, 6) for v in slot],
        'parent_uid': parent_uid,
        'depth': depth,
        'arrangement_id': template_id,
        'adjustment_applied': adj_applied,
        'labware': None,
        'evidence': _evidence_node(ws_path, {
            'position': ev_pos or 'no ArrangementTemplate resolved for TemplateID=%s' % template_id,
            'orientation': ev_rot,
            'size': 'Sites/%s.xsit SiteTemplate/Dimension' % site_guid,
            'site_offset': ('%s ArrangementTemplate[InternalID=%s] SiteOffsets'
                            '[Key=%d] (absent -> [0,0,0])'
                            % (os.path.basename(tmpl.path), tmpl.internal_id, key))
                           if tmpl is not None else
                           'no arrangement template; site_offset defaults to [0,0,0]',
            'connector': 'site instance ConnectorTemplateGuid -> Connectors/*.xcon',
        }),
        'children': [],
    }
    if stale is not None:
        node['position_stale_fallback'] = True
        node['position_stale_candidates'] = stale['candidates']
        node['position_stale_tie'] = bool(stale['tied'])
        node['evidence']['position_stale'] = (
            'Arrangement/TemplateID=%s not present in %s; recovered by site-guid '
            'signature, %d candidate(s), best overlap %d slot(s), selected %s%s'
            % (stale['template_id_requested'], os.path.basename(str(comp_guid)),
               stale['candidate_count'], stale['overlap_best'], stale['selected'],
               ' (TIE: candidate set recorded, not silently first)' if stale['tied'] else ''))
    if arrangement_copies > 1:
        node['arrangement_candidates'] = arrangement_copies
        st.statistics['arrangement_ambiguous'] += 1
        if copy_selected is not None:
            node['arrangement_copy_selected'] = copy_selected
            node['evidence']['arrangement_copy'] = (
                '%s has %d ArrangementTemplate elements with InternalID=%s; this '
                'site (BaseTemplateGuid=%s) is owned by copy #%d only '
                '(PositionInParent %s), so that copy supplied the offset'
                % (os.path.basename(str(comp_guid)), arrangement_copies,
                   (tmpl.internal_id if tmpl is not None else template_id),
                   site_guid, copy_selected,
                   [round(v, 6) for v in tmpl.position] if tmpl is not None else None))
            if key != key_workspace:
                node['site_key_workspace'] = key_workspace
                node['evidence']['arrangement_copy'] += (
                    '; slot key remapped %d -> %d (the copy indexes this site '
                    'template at key %d)' % (key_workspace, key, key))
        elif copy_unresolved is not None:
            node['arrangement_copy_unresolved'] = copy_unresolved
            node['evidence']['arrangement_copy'] = (
                'copy selection left unresolved (%s); fell back to the store '
                'template (last element wins)' % copy_unresolved)
        node['evidence']['arrangement_candidates'] = (
            '%s contains %d ArrangementTemplate elements with InternalID=%s'
            % (os.path.basename(str(comp_guid)), arrangement_copies,
               (tmpl.internal_id if tmpl is not None else template_id)))

    # ---- connector: child placement inside the site frame ----------------
    conn_guid = text(site_val, 'ConnectorTemplateGuid') or ZERO_GUID
    conn = st.load_connector(conn_guid)
    conn_src = 'connector'
    if conn is None and occupied:
        # fall back to the connector that matches the placed component, then
        # to any default connector of this site template
        cc_guid0 = (text(cc, 'CarrierOrLabwareTemplateGUID') or '').lower()
        cands = st.connectors_for_site(site_guid)
        pick = [c for c in cands if (c.component_guid or '').lower() == cc_guid0]
        if not pick:
            pick = [c for c in cands if c.is_default]
        conn = pick[0] if pick else None
        conn_src = 'connector_default'
        if conn is None:
            st.statistics['position_fallbacks'] += 1
            st.statistics['position_fallbacks_connector'] += 1
            node['evidence']['connector_warning'] = (
                'no .xcon for ConnectorTemplateGuid=%s and no default for site %s; '
                'child placed at site origin' % (conn_guid, site_guid))

    if not occupied:
        # keep the empty slot; optionally expose unambiguous default occupants
        cands = [c for c in st.connectors_for_site(site_guid) if c.is_default]
        if cands:
            entry = {
                'site_uid': uid,
                'site_guid': site_guid,
                'site_name': node['name'],
                'matrix': node['matrix'],
                'default_count': len(cands),
                'ambiguous': len(cands) > 1,
            }
            if expand_defaults and len(cands) == 1:
                cand_node = _candidate_node(st, cands[0], m_site, uid, depth)
                entry['candidate'] = cand_node
                node['children'].append(cand_node)
            shell.append(entry)
        return node

    # ---- placed child ----------------------------------------------------
    cc_guid = (text(cc, 'CarrierOrLabwareTemplateGUID') or '')
    child_comp = st.load_component(cc_guid)
    labware = _labware_of(cc)
    if conn is not None:
        child_pos = conn.position
        child_rot = conn.orientation
    else:
        child_pos = (0.0, 0.0, 0.0)
        child_rot = IDENTITY3
        conn_src = 'none'
    m_child = mat_mul(m_site, mat_from(child_pos, child_rot))

    child_uid = uid + '/cc'
    idx['n'] += 1
    display = (labware or {}).get('name') or (child_comp.name if child_comp else cc_guid)
    cc_node = {
        'id': text(cc, 'InternalID') or child_uid,
        'uid': child_uid,
        'name': display,
        'kind': 'component' if child_comp is not None else 'labware',
        'template_guid': cc_guid,
        'component_guid': cc_guid,
        'mesh_guid': child_comp.mesh_guid if child_comp else None,
        'mesh_name': child_comp.mesh_name if child_comp else None,
        # proxy=true：这个网格是 tools/make_proxy_mesh.py 按 .xcmp 尺寸生成的替代几何，
        # 不是软件本体网格。前端照常渲染，但要能看出它是 proxy（见 assets/meshes/_proxy.json）。
        'proxy': bool(child_comp.mesh_proxy) if child_comp else False,
        'proxy_reason': (child_comp.mesh_proxy_reason if child_comp else None),
        'matrix': mat_round(m_child),
        'local_pos': [round(v, 6) for v in child_pos],
        'size': list(child_comp.dimension) if child_comp else None,
        'pos_source': conn_src if conn is not None else 'none',
        'pos_source_class': pos_source_class(conn_src if conn is not None else 'none'),
        'occupied': True,
        'rot_z_deg': rot_z_deg(m_child),
        'site_index': key,
        'grid_index': None,
        'parent_uid': uid,
        'depth': depth + 1,
        'component_name': child_comp.name if child_comp else None,
        'functional_group': child_comp.functional_group if child_comp else None,
        'footprint': child_comp.footprint if child_comp else None,
        'connector_guid': (conn.guid if conn is not None else conn_guid),
        'labware': labware,
        'evidence': _evidence_node(ws_path, {
            'position': ('Connectors/%s.xcon ConnectorTemplate/PositionInParent (%s,%s,%s)'
                         % ((conn.guid if conn is not None else conn_guid),
                            _n(child_pos[0]), _n(child_pos[1]), _n(child_pos[2])))
                        if conn is not None else
                        'no connector; child placed at site origin',
            'orientation': ('Connectors/%s.xcon ConnectorTemplate/Orientation'
                            % (conn.guid if conn is not None else conn_guid))
                           if conn is not None else None,
            'size': 'Components/%s.xcmp .../CarrierOrLabwareTemplate/Dimension' % cc_guid,
            'mesh': 'Components/%s.xcmp Payload/Reference[TypeId=WorktableMesh]' % cc_guid,
            'labware': 'site instance ConnectedComponent/*',
        }),
        'children': [],
    }
    if child_comp is not None and (child_comp.mesh_guid or child_comp.dimension[0] or child_comp.dimension[1]):
        p = st.mesh_path(child_comp.mesh_guid)
        if child_comp.mesh_guid:
            st.statistics['mesh_files_present' if p else 'mesh_files_missing'] += 1

    cc_node['children'] = _expand_container(
        st, cc, child_comp, m_child, child_uid, depth + 2, idx,
        shell, ws_path, expand_defaults)
    node['children'].append(cc_node)
    return node


def _candidate_node(st, conn, site_matrix, site_uid, depth):
    """A component that *could* occupy an empty slot (single-default sites only)."""
    comp = st.load_component(conn.component_guid)
    m = mat_mul(site_matrix, mat_from(conn.position, conn.orientation))
    return {
        'uid': site_uid + '/default',
        'name': comp.name if comp else conn.component_guid,
        'kind': 'component_candidate',
        'template_guid': conn.component_guid,
        'mesh_guid': comp.mesh_guid if comp else None,
        'mesh_name': comp.mesh_name if comp else None,
        'proxy': bool(comp.mesh_proxy) if comp else False,
        'proxy_reason': (comp.mesh_proxy_reason if comp else None),
        'matrix': mat_round(m),
        'local_pos': [round(v, 6) for v in conn.position],
        'size': list(comp.dimension) if comp else None,
        'pos_source': 'connector',
        'pos_source_class': 'none',
        'occupied': False,
        'speculative': True,
        'connector_guid': conn.guid,
        'depth': depth + 1,
    }


def _labware_of(cc):
    if cc is None:
        return None
    name = None
    ln = child(cc, 'LabwareName')
    if ln is not None:
        for kv in ln.iter():
            if tag(kv) == 'Value' and (kv.text or '').strip():
                name = (kv.text or '').strip()
                break
    rec = {
        'name': name,
        'barcode': (text(cc, 'LabwareBarcode') or None),
        'label_or_barcode': (text(cc, 'CustomLabelOrBarcode') == 'true'),
        'base_location_identifier': (text(cc, 'BaseLocationIdentifier') or None),
        'base_location_connector': (text(cc, 'BaseLocationConnectorIdentifier') or None),
        'lid_identifier': (text(cc, 'LidIdentifier') or None),
        'tip_status': (text(cc, 'TipStatus') or None),
        'workspace_delta_level': fnum(text(cc, 'WorkspaceDeltaLevel'), 0.0),
        'show_label': (text(cc, 'ShowLabel') == 'true'),
        'template_guid': (text(cc, 'CarrierOrLabwareTemplateGUID') or None),
    }
    if not any(v for k, v in rec.items() if k not in ('workspace_delta_level', 'label_or_barcode', 'show_label')):
        return None
    return rec


def _n(v):
    if v is None:
        return '?'
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return ('%.4f' % v).rstrip('0').rstrip('.')


# ----------------------------------------------------------------------------
# statistics
# ----------------------------------------------------------------------------


def _walk(nodes, fn, parent=None):
    for n in nodes:
        fn(n, parent)
        _walk(n.get('children') or [], fn, n)


def bbox_of(nodes):
    """World-space AABB over every node's (matrix, size) box."""
    lo = [float('inf')] * 3
    hi = [float('-inf')] * 3
    boxes = []

    def visit(n, _p):
        size = n.get('size')
        m = n.get('matrix')
        if not size or not m:
            return
        xs = (0.0, size[0])
        ys = (0.0, size[1])
        zs = (0.0, size[2])
        pts = [mat_apply(m, (x, y, z)) for x in xs for y in ys for z in zs]
        nlo = [min(p[i] for p in pts) for i in range(3)]
        nhi = [max(p[i] for p in pts) for i in range(3)]
        for i in range(3):
            lo[i] = min(lo[i], nlo[i])
            hi[i] = max(hi[i], nhi[i])
        boxes.append((n['uid'], n['kind'], n.get('name'), nlo, nhi))

    _walk(nodes, visit)
    if not boxes:
        return None
    return {'min': [round(v, 3) for v in lo], 'max': [round(v, 3) for v in hi],
            'size': [round(hi[i] - lo[i], 3) for i in range(3)],
            'boxes': boxes}


def _tree_stats(nodes):
    kinds = {}
    depths = {}
    zrot = {}
    pos_src = {}
    pos_cls = {}
    occ = {'occupied': 0, 'empty': 0}

    def visit(n, _p):
        kinds[n['kind']] = kinds.get(n['kind'], 0) + 1
        d = n.get('depth', 0)
        depths[d] = depths.get(d, 0) + 1
        zrot[n.get('rot_z_deg', 0.0)] = zrot.get(n.get('rot_z_deg', 0.0), 0) + 1
        ps = n.get('pos_source')
        pos_src[ps] = pos_src.get(ps, 0) + 1
        pc = n.get('pos_source_class', pos_source_class(ps))
        pos_cls[pc] = pos_cls.get(pc, 0) + 1
        if n['kind'] == 'site':
            occ['occupied' if n.get('occupied') else 'empty'] += 1

    _walk(nodes, visit)
    bb = bbox_of(nodes)
    return {
        'node_count': sum(kinds.values()),
        'by_kind': kinds,
        'by_depth': dict(sorted(depths.items())),
        'by_rot_z_deg': {str(k): v for k, v in sorted(zrot.items())},
        'by_pos_source': pos_src,
        'by_pos_source_class': dict(sorted(pos_cls.items())),
        'sites': occ,
        'bbox_mm': {k: bb[k] for k in ('min', 'max', 'size')} if bb else None,
        'bbox_nodes': bb['boxes'] if bb else [],
    }


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_num_list(o):
    return isinstance(o, list) and o and all(_is_num(v) for v in o)


def _is_num_matrix(o):
    return (isinstance(o, list) and o and all(isinstance(r, list) and r and
                                              all(_is_num(v) for v in r) for r in o))


def _json_num(v):
    if isinstance(v, float):
        if v == int(v) and abs(v) < 1e15:
            return repr(v)
        return repr(round(v, 6))
    return json.dumps(v)


def _dump(obj, out, level=0, indent=1, width=96):
    """JSON writer that keeps numeric vectors/matrices on a single line."""
    pad = ' ' * (indent * level)
    pad_in = ' ' * (indent * (level + 1))
    if isinstance(obj, dict):
        if not obj:
            out.append('{}')
            return
        out.append('{\n')
        items = list(obj.items())
        for i, (k, v) in enumerate(items):
            out.append(pad_in)
            out.append(json.dumps(str(k), ensure_ascii=False))
            out.append(': ')
            _dump(v, out, level + 1, indent, width)
            out.append(',\n' if i < len(items) - 1 else '\n')
        out.append(pad + '}')
        return
    if isinstance(obj, list):
        if _is_num_list(obj) or _is_num_matrix(obj):
            flat = json.dumps(obj, ensure_ascii=False)
            if _is_num_matrix(obj):
                flat = '[' + ', '.join(
                    '[' + ', '.join(_json_num(v) for v in row) + ']' for row in obj) + ']'
            else:
                flat = '[' + ', '.join(_json_num(v) for v in obj) + ']'
            out.append(flat)
            return
        if not obj:
            out.append('[]')
            return
        out.append('[\n')
        for i, v in enumerate(obj):
            out.append(pad_in)
            _dump(v, out, level + 1, indent, width)
            out.append(',\n' if i < len(obj) - 1 else '\n')
        out.append(pad + ']')
        return
    if _is_num(obj):
        out.append(_json_num(obj))
        return
    out.append(json.dumps(obj, ensure_ascii=False))


def write_json(doc, path, indent=1):
    out = []
    _dump(doc, out, 0, indent)
    out.append('\n')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(''.join(out))


# ----------------------------------------------------------------------------
# instrument configuration (cross-check for --expand-defaults candidates)
# ----------------------------------------------------------------------------

#: ``system.config`` 的路径（环境变量 ``FLUENT_INSTRUMENT_CONFIG``）。
#: 这里是**快照**；真正读配置时用 :func:`instrument_configuration`，它容忍文件不存在。
INSTRUMENT_CONFIG_PATH = paths.instrument_config(must_exist=False)

#: footprints / names that only exist when the machine has a cabinet fitted
_ENCLOSURE_FOOTPRINTS = ('FrameSideWall',)
_ENCLOSURE_WORDS = ('wall', 'pane', 'plexiglas')
_BARCODE_WORDS = ('barcode', 'scanner')


def instrument_configuration(path=None):
    """Read the live instrument configuration into a flat, honest fact dict.

    ``system.config`` (``InstrumentInformation/InstrumentConfiguration``) is the
    configuration the runtime actually loaded; it is byte-identical to
    ``InstrumentConfigurations/1080_liqFCA_MCA_RGA.config`` on this machine
    (same SHA-256), so the preset name does not have to be guessed.

    Returns ``None`` when the file is missing; callers must then report
    ``no_gate`` instead of inventing a verdict.
    """
    path = path or INSTRUMENT_CONFIG_PATH
    if not os.path.exists(path):
        return None
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return None
    facts = {'config_file': path, 'device_suffixes': []}
    for conf in children(root, 'Configuration'):
        suffix = conf.get('IdSuffix') or ''
        facts['device_suffixes'].append(suffix)
        typ = (conf.get('Type') or '').split('.')[-1]
        if typ == 'InstrumentConfiguration':
            ic = child(conf, 'InstrumentConfiguration')
            facts['instrument_type'] = text(ic, 'InstrumentType')
            facts['instrument_size'] = text(child(ic, 'InstrumentSize'), 'Value')
            facts['chassis_name'] = text(child(ic, 'ChassisName'), 'Value')
            facts['serial_number'] = text(ic, 'SerialNumber')
            facts['cabinet_available'] = (
                text(child(child(ic, 'Cabinet'), 'CabinetAvailable'), 'Value') == 'true')
            facts['extension1_available'] = (
                text(child(child(ic, 'Extension1'), 'ExtensionAvailable'), 'Value') == 'true')
            facts['extension2_available'] = (
                text(child(child(ic, 'Extension2'), 'ExtensionAvailable'), 'Value') == 'true')
            facts['instrument_x_range'] = fnum(text(ic, 'InstrumentXRange'))
        elif typ == 'CgaSetupConfiguration':
            cga = child(conf, 'CgaSetupConfiguration')
            facts['barcode_reader_mounting'] = text(cga, 'BarcodeReaderMounting')
            facts['gripper_type'] = text(cga, 'GripperType')
    facts['device_suffixes'] = sorted(set(facts['device_suffixes']))
    facts['cabinet_gate'] = ('CabinetAvailable' if 'cabinet_available' in facts else None)
    return facts


def candidate_config_support(comp, name, facts):
    """('absent'|'present'|'no_gate', basis) for one --expand-defaults candidate.

    Only marks, never decides instantiation: the node keeps
    ``speculative=true`` either way.
    """
    if facts is None:
        return 'no_gate', ('instrument configuration not found at %s; nothing to '
                           'cross-check against' % INSTRUMENT_CONFIG_PATH)
    fp = ((comp.footprint if comp else None) or '')
    fg = ((comp.functional_group if comp else None) or '')
    lname = (name or '').lower()
    # 1) enclosure hardware (front/back walls, panes) belongs to the cabinet
    if fp in _ENCLOSURE_FOOTPRINTS or any(w in lname for w in _ENCLOSURE_WORDS):
        if facts.get('cabinet_available'):
            return 'present', ('enclosure hardware (footprint=%s) and the config '
                               'reports CabinetAvailable=true' % (fp or '?'))
        return 'absent', ('enclosure hardware (footprint=%s, name=%r) needs a '
                          'cabinet, and %s says CabinetAvailable=false '
                          '(Extension1=%s, Extension2=%s) -> not fitted on this '
                          'instrument'
                          % (fp or '?', name, os.path.basename(facts['config_file']),
                             facts.get('extension1_available'),
                             facts.get('extension2_available')))
    # 2) barcode readers: the config only knows the gripper-mounted reader
    if any(w in lname for w in _BARCODE_WORDS):
        mount = facts.get('barcode_reader_mounting')
        if mount and str(mount).lower() not in ('none', 'false', ''):
            return 'present', 'config reports BarcodeReaderMounting=%r' % (mount,)
        return 'no_gate', ('the only barcode field in the config is the gripper '
                           'reader mounting (%r) and no scanner device appears in '
                           'the %d-entry device inventory -- that says nothing '
                           'about a nest-mounted scanner, so presence is '
                           'unconfirmed'
                           % (mount, len(facts['device_suffixes'])))
    # 3) everything else has no per-item switch in the instrument config
    return 'no_gate', ('no configuration switch exists for %r (functional group '
                       '%r, footprint %r): its presence is a workspace/runtime '
                       'fact, not an instrument-configuration fact'
                       % (name, fg or '?', fp or '?'))


def speculative_expansion_report(nodes, st, shell=None):
    """Annotate every ``component_candidate`` with the config cross-check.

    Two populations are reported:
      * ``candidates``   -- nodes that ``--expand-defaults`` actually emitted;
      * ``would_expand`` -- empty sites whose site template has **exactly one**
        default connector, i.e. the very slots ``--expand-defaults`` would fill.
        Reported even when the expansion flag is off, so a plain product still
        carries the cross-check for those 21 slots.

    Marking only: instantiation logic is untouched.
    """
    facts = instrument_configuration()
    rows = []
    counts = {'absent': 0, 'present': 0, 'no_gate': 0}
    would = {'absent': 0, 'present': 0, 'no_gate': 0}

    def annotate(target, name, comp, via):
        support, basis = candidate_config_support(comp, name, facts)
        target['speculative_config_support'] = support
        target['speculative_basis'] = basis
        return {
            'via': via, 'name': name,
            'functional_group': (comp.functional_group if comp else None),
            'footprint': (comp.footprint if comp else None),
            'template_guid': (comp.guid if comp else None),
            'config_support': support, 'basis': basis,
        }

    def visit(n, _p):
        if n.get('kind') != 'component_candidate':
            return
        comp = st.load_component(n.get('template_guid') or '')
        row = annotate(n, n.get('name'), comp, 'component_candidate (--expand-defaults)')
        row['uid'] = n['uid']
        counts[row['config_support']] += 1
        ev = n.get('evidence')
        if isinstance(ev, dict):
            ev.setdefault('fields', {})['speculative'] = row['basis']
        rows.append(row)

    _walk(nodes, visit)

    for entry in (shell or []):
        if entry.get('default_count') != 1:
            continue
        cands = [c for c in st.connectors_for_site(entry.get('site_guid')) if c.is_default]
        if len(cands) != 1:
            continue
        comp = st.load_component(cands[0].component_guid)
        name = comp.name if comp else cands[0].component_guid
        row = annotate(entry, name, comp, 'shell_candidate (default_count=1)')
        row['site_uid'] = entry.get('site_uid')
        row['site_name'] = entry.get('site_name')
        would[row['config_support']] += 1
        rows.append(row)

    return {
        'config_file': (facts or {}).get('config_file'),
        'config_facts': ({k: v for k, v in facts.items()
                          if k not in ('config_file', 'device_suffixes')}
                         if facts else None),
        'device_suffixes': (facts or {}).get('device_suffixes'),
        'candidates': sum(counts.values()),
        'by_config_support': counts,
        'would_expand': sum(would.values()),
        'would_expand_by_config_support': would,
        'rule': ('absent = a config switch exists and says the hardware is not '
                 'fitted; present = a switch confirms it; no_gate = the '
                 'instrument configuration has no per-item switch for it.  '
                 'Marking only: instantiation logic is unchanged'),
        'items': rows,
    }


def build_document(ws_path, expand_defaults=False, include_shell=True, indent=1):
    st = store()
    nodes, stats = resolve_workspace(ws_path, st=st,
                                     expand_defaults=expand_defaults,
                                     include_shell=include_shell, with_stats=True)

    # attach the resolved .xmsh path next to mesh_guid so a renderer never has
    # to guess the file name
    def _mesh(n, _p):
        g = n.get('mesh_guid')
        n['mesh_file'] = (st.mesh_path(g) if g else None)

    _walk(nodes, _mesh)
    prof = profile_workspace(ws_path)
    overlaps = overlaps_of(nodes, top=10)
    shell_list = stats.get('shell_candidates') or []
    speculative = speculative_expansion_report(nodes, st, shell=shell_list)
    root_offsets = [{'uid': n['uid'], 'name': n.get('name'),
                     'mesh_origin_z': n.get('mesh_origin_z'),
                     'render_offset': n.get('render_offset'),
                     'size': n.get('size')}
                    for n in nodes if n.get('kind') == 'worktable']
    doc = {
        'meta': {
            'tool': 'core/worktable.py',
            'generated_at': datetime.datetime.now().isoformat(timespec='seconds'),
            'data_root': st.root,
            'workspace_file': os.path.abspath(ws_path),
            'workspace_file_mtime': _iso(prof['mtime']),
            'workspace_name': prof['name'],
            'labware_names': prof['labware_names'],
            'expand_defaults': bool(expand_defaults),
            'units': 'mm',
            'axes': 'X = worktable width, Y = depth, Z = up',
            'matrix_layout': 'column-vector 4x4, world = M @ [x,y,z,1], M[i][3] = translation',
            'pos_source_class_map': dict(sorted(POS_SOURCE_CLASS_MAP.items())),
            'mesh_origin_convention': (
                'root mesh local origin is decided from the data (min z of the '
                'direct child site nodes vs -size_z, tol %s mm) and published as '
                'worktables[*].mesh_origin_z / render_offset; matrices are NOT '
                'pre-shifted' % _n(RENDER_OFFSET_TOL_MM)),
            'root_render_offsets': root_offsets,
            'overlaps_top': overlaps,
            'overlaps_note': (
                'AABB intersection / smaller box volume, ancestor-descendant '
                'pairs excluded, site wireframes excluded; non-nested pairs mean '
                'the source .xwsp puts two components in the same space (known '
                'source-data conflicts, they are not parser errors)'),
            'speculative_expansion': speculative,
            'stats': {k: v for k, v in stats.items() if k not in ('bbox_nodes', 'shell_candidates')},
            'store_statistics': st.statistics,
        },
        'shell_candidates': stats.get('shell_candidates', []) if include_shell else [],
        'worktables': nodes,
    }
    return doc


# ----------------------------------------------------------------------------
# diagnostics: template audit + overlap self-check
# ----------------------------------------------------------------------------


def audit_templates(st=None):
    """Template-level census over ``Components/*.xcmp`` read as raw XML.

    The store view keys arrangements by InternalID and therefore collapses
    duplicates (1063 raw elements -> 835 store entries).  Any statement about
    "all 1063 templates" has to be made here, on the raw elements.

    Reports:
      * ``census``      -- template / SiteOffsets totals with their denominators
      * ``mismatch``    -- templates whose SiteOffsets count != Sx*Sy*Sz
      * ``duplicate_internal_ids`` -- groups of same-InternalID templates inside
                        one component (the store can only keep the last one)
    """
    st = st or store()
    census = {
        'component_files': 0,
        'components_without_carrier_template': 0,
        'arrangement_templates': 0,
        'grid_product_sum': 0,
        'site_offsets_entries': 0,
        'site_offsets_nonzero': 0,
        'site_offsets_max_abs_mm': 0.0,
        'store_visible_arrangements': 0,
    }
    mismatch = []
    dups = []
    for p in sorted(glob.glob(os.path.join(st.root, 'Components', '*.xcmp'))):
        census['component_files'] += 1
        try:
            root = ET.parse(p).getroot()
        except ET.ParseError:
            continue
        payload = child(root, 'Payload')
        pdata = child(payload, 'PayloadData') or child(root, 'PayloadData')
        wtc = child(pdata, 'WorktableComponent')
        clt = child(wtc, 'CarrierOrLabwareTemplate')
        base = os.path.basename(p)
        if clt is None:
            census['components_without_carrier_template'] += 1
            continue
        guid = (text(clt, 'GUID') or base[:-len('.xcmp')]).lower()
        name = text(clt, 'Name') or text(payload, 'ObjectName') or ''
        by = {}
        for at in children(child(clt, 'Arrangements'), 'ArrangementTemplate'):
            census['arrangement_templates'] += 1
            iid = (text(at, 'InternalID') or '').lower()
            by.setdefault(iid, []).append(at)
            sx = int(fnum(text(at, 'SitesInX'), 1) or 1)
            sy = int(fnum(text(at, 'SitesInY'), 1) or 1)
            sz = int(fnum(text(at, 'SitesInZ'), 1) or 1)
            prod = sx * sy * sz
            census['grid_product_sum'] += prod
            kvs = children(child(at, 'SiteOffsets'), 'KeyValueOfintVector3DOWqAvU1B')
            keys = []
            for kv in kvs:
                k = int(fnum(text(kv, 'Key'), 0) or 0)
                keys.append(k)
                v = vec3(child(kv, 'Value'))
                m = max(abs(x) for x in v)
                if m > 0.0:
                    census['site_offsets_nonzero'] += 1
                    census['site_offsets_max_abs_mm'] = max(
                        census['site_offsets_max_abs_mm'], round(m, 6))
            census['site_offsets_entries'] += len(keys)
            if len(set(keys)) != prod or len(keys) != prod:
                ks = set(keys)
                mismatch.append({
                    'component': name,
                    'component_guid': guid,
                    'file': base,
                    'internal_id': iid,
                    'sites_in': [sx, sy, sz],
                    'product': prod,
                    'entries': len(keys),
                    'missing_keys': sorted(set(range(prod)) - ks),
                    'duplicate_keys': sorted(k for k in ks if keys.count(k) > 1),
                    'out_of_range_keys': sorted(k for k in ks if k < 0 or k >= prod),
                })
        for iid, lst in by.items():
            if len(lst) > 1:
                dups.append({
                    'component': name,
                    'component_guid': guid,
                    'file': base,
                    'internal_id': iid,
                    'copies': len(lst),
                    'origins': [list(vec3(child(a, 'PositionInParent'))) for a in lst],
                    'sites_in': [[int(fnum(text(a, 'SitesInX'), 1) or 1),
                                  int(fnum(text(a, 'SitesInY'), 1) or 1),
                                  int(fnum(text(a, 'SitesInZ'), 1) or 1)] for a in lst],
                    'note': 'store indexes arrangements by InternalID -> only the '
                            'last element is reachable through Component.arrangements',
                })
        census['store_visible_arrangements'] += len(by)
    mismatch.sort(key=lambda r: r['component'].lower())
    dups.sort(key=lambda r: r['component'].lower())
    return {
        'tool': 'core/worktable.py audit',
        'generated_at': datetime.datetime.now().isoformat(timespec='seconds'),
        'data_root': st.root,
        'census': census,
        'templates_with_count_mismatch': len(mismatch),
        'templates_with_count_mismatch_note': (
            'n != SitesInX*SitesInY*SitesInZ; every shipped case is one entry '
            'short (an all-zero slot is simply not written), so the missing key '
            'resolves to [0,0,0] and the position is unaffected'),
        'mismatch': mismatch,
        'duplicate_internal_id_groups': len(dups),
        'duplicate_internal_id_components': len({d['component_guid'] for d in dups}),
        'duplicate_internal_id_extra_elements': sum(d['copies'] - 1 for d in dups),
        'duplicate_internal_ids': dups,
    }


def cmd_audit(argv):
    out = None
    args = list(argv)
    for a in list(args):
        if a.startswith('--'):
            args.remove(a)
    if args:
        out = args[0]
    rep = audit_templates()
    c = rep['census']
    print('component files                 : %d' % c['component_files'])
    print('arrangement templates (raw)     : %d' % c['arrangement_templates'])
    print('  visible through the store     : %d  (duplicates collapse)'
          % c['store_visible_arrangements'])
    print('grid product sum Sx*Sy*Sz       : %d' % c['grid_product_sum'])
    print('SiteOffsets entries             : %d  (non-zero %d, max |comp| %.3f mm)'
          % (c['site_offsets_entries'], c['site_offsets_nonzero'],
             c['site_offsets_max_abs_mm']))
    print('templates with count mismatch   : %d' % rep['templates_with_count_mismatch'])
    print('duplicate InternalID groups     : %d  (%d components, %d extra elements)'
          % (rep['duplicate_internal_id_groups'],
             rep['duplicate_internal_id_components'],
             rep['duplicate_internal_id_extra_elements']))
    print()
    print('%-46s %-11s %6s %7s  %s'
          % ('component', 'SitesIn', 'prod', 'entries', 'missing keys'))
    for r in rep['mismatch'][:200]:
        print('%-46s %-11s %6d %7d  %s'
              % (r['component'][:46], str(r['sites_in']), r['product'], r['entries'],
                 r['missing_keys'][:8]))
    if out:
        d = os.path.dirname(os.path.abspath(out))
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        write_json(rep, out)
        print('written: %s' % os.path.abspath(out))
    return 0


def cmd_overlap(argv):
    args = list(argv)
    top = 20
    if '--top' in args:
        i = args.index('--top')
        top = int(args[i + 1])
        del args[i:i + 2]
    include_sites = '--include-sites' in args
    args = [a for a in args if a != '--include-sites']
    include_nested = '--include-nested' in args
    args = [a for a in args if a != '--include-nested']
    if not args:
        print('usage: worktable.py overlap <product.json> [--top N] '
              '[--include-sites] [--include-nested]')
        return 2
    path = args[0]
    with open(path, encoding='utf-8') as f:
        doc = json.load(f)
    nodes = doc.get('worktables') or []
    rows = overlaps_of(nodes, top=top, include_sites=include_sites,
                       include_nested=include_nested)
    print('product : %s' % os.path.abspath(path))
    print('pairs   : %d (ancestor/descendant %s, sites %s)'
          % (len(rows), 'included' if include_nested else 'excluded',
             'included' if include_sites else 'excluded'))
    print('%-7s %-8s %-40s  %-40s' % ('ratio', 'inter mm3', 'a', 'b'))
    for r in rows:
        print('%-7.4f %-8.0f %-40s  %-40s'
              % (r['ratio'], r['intersection_mm3'],
                 (r['a']['name'] or '')[:38] + ' ' + r['a']['uid'][-12:],
                 (r['b']['name'] or '')[:38] + ' ' + r['b']['uid'][-12:]))
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == 'audit':
        return cmd_audit(argv[1:])
    if argv and argv[0] == 'overlap':
        return cmd_overlap(argv[1:])
    expand = '--expand-defaults' in argv
    argv = [a for a in argv if a != '--expand-defaults']
    no_shell = '--no-shell' in argv
    argv = [a for a in argv if a != '--no-shell']
    indent = 1
    if '--indent' in argv:
        i = argv.index('--indent')
        indent = int(argv[i + 1])
        del argv[i:i + 2]
    if len(argv) < 2:
        print(__doc__)
        return 2
    src, dst = argv[0], argv[1]
    note = None
    if src.lower() == 'auto':
        src, note, _profiles = pick_auto_workspace()
        print('auto -> %s  (%s)' % (src, note))
    if not os.path.isabs(src):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cand = os.path.join(here, src)
        if os.path.exists(cand):
            src = cand
    if not os.path.exists(src):
        print('workspace not found: %s' % src, file=sys.stderr)
        return 2
    doc = build_document(src, expand_defaults=expand, include_shell=not no_shell,
                         indent=indent)
    if note:
        doc['meta']['auto_choice'] = note
    d = os.path.dirname(os.path.abspath(dst))
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    write_json(doc, dst, indent=indent)
    st = doc['meta']['stats']
    print('workspace : %s (%s)' % (doc['meta']['workspace_file'], doc['meta']['workspace_name']))
    print('nodes     : %d  %s' % (st['node_count'], st['by_kind']))
    print('sites     : %s' % (st['sites'],))
    print('pos_source: %s' % (st['by_pos_source'],))
    if st.get('bbox_mm'):
        print('bbox mm   : min=%s max=%s size=%s'
              % (st['bbox_mm']['min'], st['bbox_mm']['max'], st['bbox_mm']['size']))
    print('written   : %s' % os.path.abspath(dst))
    return 0


if __name__ == '__main__':
    sys.exit(main())

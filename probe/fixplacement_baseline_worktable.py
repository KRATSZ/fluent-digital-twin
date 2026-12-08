# -*- coding: utf-8 -*-
"""Tecan FluentControl worktable assembly-tree parser (VxData model).

Pure Python 3.11, stdlib only.

WHAT THIS MODULE DOES
---------------------
Reads the VisionX "VxData" XML store shipped with FluentControl and turns a
workspace instance tree (``Workspaces/*.xwsp``) into an absolute 4x4 transform
per component, ready for a renderer.

Data root (default, overridable with ``VX_WORKTABLE_ROOT``)::

    C:\\ProgramData\\Tecan\\VisionX\\DataBase\\SystemSpecific\\Worktable
        Workspaces\\*.xwsp   work-area instance tree (what the user assembled)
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
grid indexed by the site's ordinal ``Key`` (+ the optional per-slot
``SiteOffsets`` micro-nudge).  The enumeration order was measured: the Y axis
varies fastest, then X, then Z, i.e.
``key = (z*SitesInX + x)*SitesInY + y``.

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

``pos_source`` values
---------------------
``"template"``    offset came from xcmp ArrangementTemplate.PositionInParent
                  (+ grid index * SiteSpacing, + SiteOffsets).
``"adjustment"``  offset came from the site instance's ``Adjustment``
                  (never non-identity in the shipped 118 workspaces).
``"connector"``   offset came from the xcon ``PositionInParent`` (child
                  component inside a site frame).
``"worktable"``   the root worktable's own ``Position_in_parent`` was used.
``"none"``        no position data at this level; ``local_pos`` is [0,0,0] and
                  that is reported, not silently invented.

CLI
---
    python core\\worktable.py <xwsp path|auto> <out.json> [--expand-defaults]
                             [--no-shell] [--indent N]

``auto`` scores the workspaces from data, not from a guessed name: a workspace
named ``RuntimeWorkspace`` wins; among equals the newest file mtime wins (the
live one is rewritten by the runtime); the number of filled ``LabwareName``
entries is used as the final tie-break.  The winning reason is recorded in the
output under ``meta.auto_choice``.
"""

from __future__ import annotations
import os as _os  # 原厂路径：环境变量优先，缺省值与厂商默认安装位一致
def _envpath(var, default):
    return _os.environ.get(var) or default

import datetime
import glob
import json
import math
import os
import sys
import xml.etree.ElementTree as ET

NS = 'http://www.tecan.com/TSCC/VisionX/VX/DataStore/VxData'
DEFAULT_ROOT = _envpath('FLUENT_WORKTABLE', _envpath('FLUENT_WORKTABLE', 'C:\\ProgramData\\Tecan\\VisionX\\DataBase\\SystemSpecific\\Worktable'))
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


def mat_identity():
    return ((1.0, 0.0, 0.0, 0.0),
            (0.0, 1.0, 0.0, 0.0),
            (0.0, 0.0, 1.0, 0.0),
            (0.0, 0.0, 0.0, 1.0))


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
    return os.environ.get('VX_WORKTABLE_ROOT') or DEFAULT_ROOT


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
            'position_fallbacks': 0,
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

        dims = vec3(child(clt, 'Dimension'))
        return Component(
            guid=(text(clt, 'GUID') or guid),
            name=(text(clt, 'Name') or text(payload, 'ObjectName') or ''),
            object_name=(text(payload, 'ObjectName') or ''),
            dimension=dims,
            mesh_guid=mesh_guid,
            mesh_name=mesh_name,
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

        Enumeration order measured from the store (float-noise block boundaries
        in SiteOffsets): Y varies fastest, then X, then Z.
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
                 'component_refs', 'arrangements', 'path')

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
         pos_source, occupied, rot_z_deg, site_index, grid_index,
         parent_uid, depth, labware: {...}|None, evidence: {...},
         children: [...]}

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
        if tmpl is None and items and comp is not None:
            # stale TemplateID (component template was re-saved after the
            # workspace was written): identify the arrangement by the site
            # templates its slots point at.
            sig = {(text(v, 'BaseTemplateGuid') or '').lower() for _, v in items}
            best, best_n = None, 0
            for cand in comp.arrangements.values():
                n = len(sig & {(g or '').lower() for g in cand.site_guids.values()})
                if n > best_n:
                    best, best_n = cand, n
            if best is not None:
                tmpl, matched_by = best, 'site-guid'
        for key, site_val in items:
            out.append(_expand_site(
                st, site_val, key, tmpl, template_id, parent_matrix, parent_uid,
                depth, idx, shell, ws_path, expand_defaults, comp_guid, matched_by))
    return out


def _expand_site(st, site_val, key, tmpl, template_id, parent_matrix, parent_uid,
                 depth, idx, shell, ws_path, expand_defaults, comp_guid,
                 matched_by=None):
    idx['n'] += 1
    site_guid = (text(site_val, 'BaseTemplateGuid') or '').lower()
    site = st.load_site(site_guid)
    internal = text(site_val, 'InternalID') or ''
    uid = '%s/s%d' % (parent_uid, idx['n'])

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
        'occupied': bool(occupied),
        'rot_z_deg': rot_z_deg(m_site),
        'site_index': key,
        'grid_index': [grid[3], grid[4], grid[5]],
        'parent_uid': parent_uid,
        'depth': depth,
        'arrangement_id': template_id,
        'adjustment_applied': adj_applied,
        'labware': None,
        'evidence': _evidence_node(ws_path, {
            'position': ev_pos or 'no ArrangementTemplate resolved for TemplateID=%s' % template_id,
            'orientation': ev_rot,
            'size': 'Sites/%s.xsit SiteTemplate/Dimension' % site_guid,
            'connector': 'site instance ConnectorTemplateGuid -> Connectors/*.xcon',
        }),
        'children': [],
    }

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
        'matrix': mat_round(m_child),
        'local_pos': [round(v, 6) for v in child_pos],
        'size': list(child_comp.dimension) if child_comp else None,
        'pos_source': conn_src if conn is not None else 'none',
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
        'matrix': mat_round(m),
        'local_pos': [round(v, 6) for v in conn.position],
        'size': list(comp.dimension) if comp else None,
        'pos_source': 'connector',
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
    occ = {'occupied': 0, 'empty': 0}

    def visit(n, _p):
        kinds[n['kind']] = kinds.get(n['kind'], 0) + 1
        d = n.get('depth', 0)
        depths[d] = depths.get(d, 0) + 1
        zrot[n.get('rot_z_deg', 0.0)] = zrot.get(n.get('rot_z_deg', 0.0), 0) + 1
        ps = n.get('pos_source')
        pos_src[ps] = pos_src.get(ps, 0) + 1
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
            'stats': {k: v for k, v in stats.items() if k not in ('bbox_nodes', 'shell_candidates')},
            'store_statistics': st.statistics,
        },
        'shell_candidates': stats.get('shell_candidates', []) if include_shell else [],
        'worktables': nodes,
    }
    return doc


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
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

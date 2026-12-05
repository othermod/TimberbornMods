using System.Collections.Generic;
using Timberborn.BaseComponentSystem;
using Timberborn.BlockSystem;
using Timberborn.BlockingSystem;
using Timberborn.Buildings;
using Timberborn.Common;
using Timberborn.Coordinates;
using Timberborn.CoreUI;
using Timberborn.EntityPanelSystem;
using Timberborn.EntitySystem;
using Timberborn.Goods;
using Timberborn.InventorySystem;
using Timberborn.Localization;
using Timberborn.SingletonSystem;
using Timberborn.SoilContaminationSystem;
using Timberborn.StatusSystem;
using Timberborn.TerrainSystem;
using Timberborn.TickSystem;
using Timberborn.WaterSystem;
using Timberborn.Workshops;
using UnityEngine;

namespace DeepWell;

// the shaft scan, the gate, the stock level and the status: DESIGN.md#the-depth-rule
public class DeepWellPump : TickableComponent, IAwakableComponent, IPostLoadableEntity, IInitializableEntity, IDeletableEntity,
    IFinishedStateListener, IPreviewValidator, IPostInitializableEntity, IPostPlacementChangeListener, IEntityDescriber
{
    private const string ShaftWarningLocKey = "Well.Placement.ShaftTooShort";
    private const string ShaftReachesLocKey = "Well.Panel.ShaftReachesBottom";
    private const string ShaftStopsLocKey = "Well.Panel.ShaftStopsAboveBottom";
    private const string ShaftBlockedStatusSprite = "BuildingNeedsWater";
    private const string ShaftBlockedStatusLocKey = "Well.Status.ShaftBlocked";
    private const string LowReachesLocKey = "Well.Panel.LowReachesBottom";
    private const string LowStopsOneLocKey = "Well.Panel.LowStopsOneAboveBottom";
    private const string LowStopsLocKey = "Well.Panel.LowStopsAboveBottom";
    private const string ShaftStopsOneLocKey = "Well.Panel.ShaftStopsOneAboveBottom";
    private const string ContaminStatusSprite = "BuildingBlockedByContamination";
    private const string ContaminStatusLocKey = "Well.Status.Contaminated";
    // the share of badwater that stops a well, and the gap that restarts it: DESIGN.md#errors
    private const float MaximumContamination = 0.05f;
    private const float ContaminationOffset = 0.005f;
    // the liquid plane rides between these heights inside the drum mouth
    private const float WaterMinY = 0.08f;
    private const float WaterMaxY = 0.67f;
    private const float WaterDiscRadius = 0.62f;
    // the Small Well's mouth: DESIGN.md#foundations
    private const float SmallWaterMinY = 0.027f;
    private const float SmallWaterMaxY = 0.223f;
    private const float SmallWaterDiscRadius = 0.207f;
    private const int WaterDiscSegments = 14;
    // the #Casing node is a unit tube at this height; the pump stretches it to the surface below
    private const float CasingTopY = 0.05f;
    private const float CasingEmbed = 0.05f;

    private static readonly ReadOnlyHashSet<BaseComponent> NoInvalidatedObjects =
        new HashSet<BaseComponent>().AsReadOnlyHashSet();

    private readonly ILoc _loc;
    private readonly IGoodService _goodService;
    private readonly ITerrainService _terrainService;
    private readonly IBlockService _blockService;
    private readonly EventBus _eventBus;
    private readonly IThreadSafeWaterMap _waterMap;
    private readonly ISoilContaminationService _soilContamination;
    private BlockableObject _blockableObject;
    private StatusToggle _contaminatedStatus;
    private StatusToggle _shaftBlockedStatus;
    private bool _blockedByContamination;
    private bool _blockedByBuilding;
    // one blocker object per cause, so one cause ending cannot unblock the other
    private readonly object _contaminationBlocker = new object();
    private readonly object _buildingBlocker = new object();
    // the blueprint's recipe and the share it was last stretched for
    private RecipeSpec _fullRateRecipe;
    private float _appliedShare = -1f;
    private bool _shafted;

    private BlockObject _blockObject;
    private BlockObjectCenter _blockObjectCenter;
    private BuildingModel _buildingModel;
    private Manufactory _manufactory;
    private Mesh _waterMesh;
    private GameObject _waterSurface;
    private Inventory _inventory;
    private Transform _casing;
    private readonly List<BlockObject> _blockCache = new List<BlockObject>();

    // the scan column in absolute cells, read from the current placement: DESIGN.md#the-depth-rule
    private Vector3Int ShaftCell => ShaftScan.ShaftCell(_blockObject);

    // the rate falls with the tiles between the tap's end and the bottom tile: one tile pumps half, two a third
    private static float OpenShare(int stop) => 1f / (stop + 2);

    public DeepWellPump(ILoc loc, IGoodService goodService, ITerrainService terrainService,
        IBlockService blockService, EventBus eventBus,
        IThreadSafeWaterMap waterMap, ISoilContaminationService soilContamination)
    {
        _loc = loc;
        _goodService = goodService;
        _terrainService = terrainService;
        _blockService = blockService;
        _eventBus = eventBus;
        _waterMap = waterMap;
        _soilContamination = soilContamination;
    }

    public void Awake()
    {
        _blockObject = GetComponent<BlockObject>();
        _blockObjectCenter = GetComponent<BlockObjectCenter>();
        _buildingModel = GetComponent<BuildingModel>();
        _manufactory = GetComponent<Manufactory>();
        _blockableObject = GetComponent<BlockableObject>();
        _contaminatedStatus = StatusToggle.CreateNormalStatusWithFloatingIcon(ContaminStatusSprite, _loc.T(ContaminStatusLocKey));
        _shaftBlockedStatus = StatusToggle.CreateNormalStatusWithFloatingIcon(ShaftBlockedStatusSprite, _loc.T(ShaftBlockedStatusLocKey));
        _shafted = GetComponent<DeepWellSpec>() != null;
        _waterMesh = NewWaterDisc(_shafted ? WaterDiscRadius : SmallWaterDiscRadius);
        DisableComponent();
    }

    public void InitializeEntity()
    {
        GetComponent<StatusSubject>().RegisterStatus(_contaminatedStatus);
        GetComponent<StatusSubject>().RegisterStatus(_shaftBlockedStatus);
        _terrainService.TerrainHeightChanged += OnTerrainHeightChanged;
        _eventBus.Register(this);
    }

    public void DeleteEntity()
    {
        _terrainService.TerrainHeightChanged -= OnTerrainHeightChanged;
        _eventBus.Unregister(this);
        UnbindInventory();
        UnityEngine.Object.Destroy(_waterMesh);
    }

    // IsFinished still reads the old value inside the exit callback: ../TeleporterStation/docs/game-internals.md, "Status icons above buildings"
    public void OnEnterFinishedState()
    {
        EnableComponent();
        BindInventory();
        RefreshShaft(finished: true);
        CheckContamination();
    }

    // a load scans before the terrain service holds its heights: DESIGN.md#the-depth-rule
    public void PostLoadEntity()
    {
        RefreshShaft(_blockObject.IsFinished);
        CheckContamination();
    }

    public override void Tick()
    {
        CheckContamination();
    }

    private void CheckContamination()
    {
        var contaminated = IsContaminated();
        if (contaminated && !_blockedByContamination)
        {
            _blockedByContamination = true;
            _blockableObject.Block(_contaminationBlocker);
        }
        else if (!contaminated && _blockedByContamination)
        {
            _blockedByContamination = false;
            _blockableObject.Unblock(_contaminationBlocker);
        }
        _contaminatedStatus.Toggle(_blockedByContamination);
    }

    // the shaft must end on terrain or the map's floor: DESIGN.md#errors
    private bool StoppedOnBuilding(int stop)
    {
        return stop >= 0 && ShaftScan.IsForeignBlock(_blockService, _blockObject,
            new Vector3Int(ShaftCell.x, ShaftCell.y, stop), _blockCache);
    }

    // DESIGN.md#errors
    private bool IsContaminated()
    {
        if (!_shafted)
        {
            return _soilContamination.SoilIsContaminated(_blockObject.Coordinates);
        }
        var shaft = ShaftCell;
        var stop = ScanShaft();
        var bottom = new Vector3Int(shaft.x, shaft.y, stop + 1);
        return _waterMap.ColumnContamination(bottom) > MaximumContamination + ContaminationOffset
            || _soilContamination.SoilIsContaminated(bottom);
    }

    public void OnExitFinishedState()
    {
        DisableComponent();
        UnbindInventory();
        RefreshShaft(finished: false);
    }

    public void PostInitializeEntity()
    {
        RefreshShaft(_blockObject.IsFinished);
    }

    public void OnPostPlacementChanged()
    {
        RefreshShaft(_blockObject.IsFinished);
    }

    public bool IsValid(out string warningMessage)
    {
        if (!_shafted)
        {
            warningMessage = string.Empty;
            return true;
        }
        var blocked = BlockedByBuilding();
        warningMessage = blocked ? _loc.T(ShaftWarningLocKey) : string.Empty;
        return !blocked;
    }

    public ReadOnlyHashSet<BaseComponent> InvalidatedObjects(out string warningMessage)
    {
        warningMessage = string.Empty;
        return NoInvalidatedObjects;
    }

    private void BindInventory()
    {
        _inventory = _manufactory.Inventory;
        _inventory.InventoryChanged += OnInventoryChanged;
        _waterSurface = new GameObject("WaterSurface");
        _waterSurface.transform.SetParent(_buildingModel.FinishedModel.transform, worldPositionStays: false);
        _waterSurface.AddComponent<MeshFilter>().sharedMesh = _waterMesh;
        _waterSurface.AddComponent<MeshRenderer>().sharedMaterial =
            _goodService.GetGood("Water").ContainerMaterial.Asset;
        RefreshLiquid();
    }

    private void UnbindInventory()
    {
        if (_inventory == null)
        {
            return;
        }
        _inventory.InventoryChanged -= OnInventoryChanged;
        _inventory = null;
        if (_waterSurface != null)
        {
            UnityEngine.Object.Destroy(_waterSurface);
            _waterSurface = null;
        }
    }

    private void OnInventoryChanged(object sender, InventoryChangedEventArgs eventArgs)
    {
        RefreshLiquid();
    }

    private void RefreshLiquid()
    {
        _waterSurface.SetActive(_inventory.TotalAmountInStock > 0f);
        if (_inventory.TotalAmountInStock <= 0f)
        {
            return;
        }
        var fill = Mathf.Clamp01((float)_inventory.TotalAmountInStock / Mathf.Max(1, _inventory.Capacity));
        var height = Mathf.Lerp(_shafted ? WaterMinY : SmallWaterMinY, _shafted ? WaterMaxY : SmallWaterMaxY, fill);
        _waterSurface.transform.SetPositionAndRotation(
            CoordinateSystem.GridToWorld(_blockObjectCenter.GridCenterGrounded + Vector3.forward * height),
            _blockObject.Orientation.ToWorldSpaceRotation());
    }

    // the scan mirrors the vanilla pipe descent without the kit: DESIGN.md#the-depth-rule
    private int ScanShaft()
    {
        var shaft = ShaftCell;
        for (var z = shaft.z; z >= 0; z--)
        {
            var cell = new Vector3Int(shaft.x, shaft.y, z);
            if (_terrainService.Underground(cell)
                || ShaftScan.IsForeignBlock(_blockService, _blockObject, cell, _blockCache))
            {
                return z;
            }
        }
        return -1;
    }

    // the panel header line: DESIGN.md#the-depth-rule
    public IEnumerable<EntityDescription> DescribeEntity()
    {
        var tiles = (_shafted ? ScanShaft() : _blockObject.CoordinatesAtBaseZ.z - 1) + 1;
        var key = tiles <= 0 ? (_shafted ? ShaftReachesLocKey : LowReachesLocKey)
            : tiles == 1 ? (_shafted ? ShaftStopsOneLocKey : LowStopsOneLocKey)
            : (_shafted ? ShaftStopsLocKey : LowStopsLocKey);
        yield return EntityDescription.CreateTextSection(SpecialStrings.RowStarter + _loc.T(key, tiles), 80);
    }

    // a foreign block in the column is warned about at placement: DESIGN.md#errors
    private bool BlockedByBuilding()
    {
        var shaft = ShaftCell;
        for (var z = shaft.z; z >= 0; z--)
        {
            if (ShaftScan.IsForeignBlock(_blockService, _blockObject, new Vector3Int(shaft.x, shaft.y, z), _blockCache))
            {
                return true;
            }
        }
        return false;
    }

    [OnEvent]
    public void OnBlockObjectSetEvent(BlockObjectSetEvent blockObjectSetEvent)
    {
        if (ShouldUpdate(blockObjectSetEvent.BlockObject.PositionedBlocks))
        {
            RefreshShaft(_blockObject.IsFinished);
        }
    }

    [OnEvent]
    public void OnBlockObjectUnsetEvent(BlockObjectUnsetEvent blockObjectUnsetEvent)
    {
        if (ShouldUpdate(blockObjectUnsetEvent.BlockObject.PositionedBlocks))
        {
            RefreshShaft(_blockObject.IsFinished);
        }
    }

    private bool ShouldUpdate(PositionedBlocks changedBlocks)
    {
        if (!_shafted)
        {
            return false;
        }
        foreach (var coordinate in changedBlocks.GetAllCoordinates())
        {
            if (coordinate.x == ShaftCell.x && coordinate.y == ShaftCell.y
                && coordinate.z <= _blockObject.CoordinatesAtBaseZ.z)
            {
                return true;
            }
        }
        return false;
    }

    private void OnTerrainHeightChanged(object sender, TerrainHeightChangeEventArgs eventArgs)
    {
        var change = eventArgs.Change.Coordinates;
        if (_shafted && change.x == ShaftCell.x && change.y == ShaftCell.y)
        {
            RefreshShaft(_blockObject.IsFinished);
        }
    }

    private void RefreshShaft(bool finished)
    {
        // the Small Well's tap ends at its own base, one tile above the tile it stands on
        var stop = _shafted ? ScanShaft() : _blockObject.CoordinatesAtBaseZ.z - 1;
        var onBuilding = _shafted && StoppedOnBuilding(stop);
        if (onBuilding != _blockedByBuilding)
        {
            _blockedByBuilding = onBuilding;
            _shaftBlockedStatus.Toggle(onBuilding);
            if (onBuilding)
            {
                _blockableObject.Block(_buildingBlocker);
            }
            else
            {
                _blockableObject.Unblock(_buildingBlocker);
            }
        }
        var share = OpenShare(stop);
        ApplyRate(share, stop, finished && !_blockObject.IsPreview);
        UpdateCasing(stop, finished && !_blockObject.IsPreview);
    }

    // the recipe's cycle time carries the rate, so the panel and production read one number: DESIGN.md#the-depth-rule
    private void ApplyRate(float share, int stop, bool stretch)
    {
        if (!stretch)
        {
            return;
        }
        if (_fullRateRecipe == null)
        {
            _fullRateRecipe = _manufactory.CurrentRecipe;
        }
        if (Mathf.Approximately(share, _appliedShare))
        {
            return;
        }
        _appliedShare = share;
        _manufactory.SetRecipe(_fullRateRecipe with { CycleDurationInHours = _fullRateRecipe.CycleDurationInHours / share });
    }

    // the casing tube spans from the drum bottom to the surface under the center: DESIGN.md#the-casing
    private void UpdateCasing(int bottom, bool measure)
    {
        if (_buildingModel.FinishedModel == null)
        {
            return;
        }
        if (_casing == null)
        {
            _casing = FindChild(_buildingModel.FinishedModel.transform, "#Casing");
            if (_casing == null)
            {
                return;
            }
        }
        if (!measure)
        {
            _casing.localScale = new Vector3(1f, 0.001f, 1f);
            return;
        }
        var surfaceY = bottom + 1 - ShaftCell.z;
        _casing.localScale = new Vector3(1f, Mathf.Max(0f, CasingTopY + CasingEmbed - surfaceY), 1f);
    }

    private static Transform FindChild(Transform root, string name)
    {
        if (root.name == name)
        {
            return root;
        }
        for (var i = 0; i < root.childCount; i++)
        {
            var found = FindChild(root.GetChild(i), name);
            if (found != null)
            {
                return found;
            }
        }
        return null;
    }

    private Mesh NewWaterDisc(float discRadius)
    {
        var mesh = new Mesh();
        var vertices = new Vector3[WaterDiscSegments + 1];
        var normals = new Vector3[WaterDiscSegments + 1];
        var triangles = new int[WaterDiscSegments * 3];
        for (var i = 0; i < WaterDiscSegments; i++)
        {
            var angle = 2f * Mathf.PI * i / WaterDiscSegments;
            vertices[i] = new Vector3(Mathf.Cos(angle) * discRadius, 0f, Mathf.Sin(angle) * discRadius);
            normals[i] = Vector3.up;
        }
        vertices[WaterDiscSegments] = Vector3.zero;
        normals[WaterDiscSegments] = Vector3.up;
        for (var i = 0; i < WaterDiscSegments; i++)
        {
            triangles[i * 3] = WaterDiscSegments;
            triangles[i * 3 + 1] = (i + 1) % WaterDiscSegments;
            triangles[i * 3 + 2] = i;
        }
        mesh.vertices = vertices;
        mesh.normals = normals;
        mesh.triangles = triangles;
        return mesh;
    }
}

using System.Collections.Generic;
using Timberborn.AssetSystem;
using Timberborn.BaseComponentSystem;
using Timberborn.BlockSystem;
using Timberborn.Buildings;
using Timberborn.Common;
using Timberborn.Coordinates;
using Timberborn.EntitySystem;
using Timberborn.Explosions;
using Timberborn.Goods;
using Timberborn.InventorySystem;
using Timberborn.Localization;
using Timberborn.SingletonSystem;
using Timberborn.StatusSystem;
using Timberborn.TerrainSystem;
using Timberborn.Workshops;
using UnityEngine;

namespace DeepWell;

// the blow, the shaft scan, the gate, the stock level and the status: DESIGN.md#the-shaft-rule
public class DeepWellPump : BaseComponent, IAwakableComponent, IInitializableEntity, IDeletableEntity,
    IFinishedStateListener, IPreviewValidator, IManufactoryLimiter,
    IPostInitializableEntity, IPostPlacementChangeListener
{
    private const string ShaftStatusSprite = "BuildingNeedsWater";
    private const string ShaftStatusLocKey = "Well.Status.ShaftTooShort";
    private const string ShaftWarningLocKey = "Well.Placement.ShaftTooShort";
    // why 1 and not 0: DESIGN.md#the-shaft-rule
    private const int LowestReachableZ = 1;
    // the vanilla dynamite boom, reused for the well's blow: docs/terrain-digging.md
    private const string ExplosionPrefabPath = "Buildings/Landscaping/Dynamite/DynamiteExplosion";
    // the liquid plane rides between these heights inside the drum mouth
    private const float WaterMinY = 0.08f;
    private const float WaterMaxY = 0.67f;
    private const float WaterDiscRadius = 0.62f;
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
    private readonly IAssetLoader _assetLoader;
    private readonly ExplosionSoundPlayer _explosionSound;

    private BlockObject _blockObject;
    private BlockObjectCenter _blockObjectCenter;
    private BuildingModel _buildingModel;
    private Manufactory _manufactory;
    private StatusToggle _shaftStatus;
    private Mesh _waterMesh;
    private GameObject _waterSurface;
    private Inventory _inventory;
    private Transform _casing;
    private readonly List<BlockObject> _blockCache = new List<BlockObject>();

    // the scan column in absolute cells, read from the current placement: DESIGN.md#the-shaft-rule
    private Vector3Int ShaftCell => ShaftScan.ShaftCell(_blockObject);

    public bool ReachesBottom => Reaches(ScanShaft());

    // terrain at the lowest layer is the map floor; a block there cuts the shaft off
    private static bool Reaches((int Bottom, bool ByTerrain) scan) =>
        scan.Bottom < LowestReachableZ - 1 || (scan.Bottom == LowestReachableZ - 1 && scan.ByTerrain);

    public DeepWellPump(ILoc loc, IGoodService goodService, ITerrainService terrainService,
        IBlockService blockService, EventBus eventBus, IAssetLoader assetLoader,
        ExplosionSoundPlayer explosionSound)
    {
        _loc = loc;
        _goodService = goodService;
        _terrainService = terrainService;
        _blockService = blockService;
        _eventBus = eventBus;
        _assetLoader = assetLoader;
        _explosionSound = explosionSound;
    }

    public void Awake()
    {
        _blockObject = GetComponent<BlockObject>();
        _blockObjectCenter = GetComponent<BlockObjectCenter>();
        _buildingModel = GetComponent<BuildingModel>();
        _manufactory = GetComponent<Manufactory>();
        _shaftStatus = StatusToggle.CreateNormalStatusWithFloatingIcon(ShaftStatusSprite, _loc.T(ShaftStatusLocKey));
        _waterMesh = NewWaterDisc();
        DisableComponent();
    }

    public void InitializeEntity()
    {
        GetComponent<StatusSubject>().RegisterStatus(_shaftStatus);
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
        BlowShaft();
        RefreshShaft(finished: true);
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
        var blocked = BlockedByBuilding();
        warningMessage = blocked ? _loc.T(ShaftWarningLocKey) : string.Empty;
        return !blocked;
    }

    public ReadOnlyHashSet<BaseComponent> InvalidatedObjects(out string warningMessage)
    {
        warningMessage = string.Empty;
        return NoInvalidatedObjects;
    }

    // production runs exactly while the pipe reaches the bottom layer
    public float ProductionEfficiency() => ReachesBottom ? 1f : 0f;

    public float MaxProductionProgressChange(float expectedProductionProgressChange) =>
        expectedProductionProgressChange;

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
        var height = Mathf.Lerp(WaterMinY, WaterMaxY, fill);
        _waterSurface.transform.SetPositionAndRotation(
            CoordinateSystem.GridToWorld(_blockObjectCenter.GridCenterGrounded + Vector3.forward * height),
            _blockObject.Orientation.ToWorldSpaceRotation());
    }

    // the scan mirrors the vanilla pipe descent without the kit: DESIGN.md#the-shaft-rule
    private (int Bottom, bool ByTerrain) ScanShaft()
    {
        var shaft = ShaftCell;
        for (var z = shaft.z; z >= 0; z--)
        {
            var (occupied, byTerrain) = IsShaftCellOccupied(shaft, z);
            if (occupied)
            {
                return (z, byTerrain);
            }
        }
        return (-1, false);
    }

    // on finish the well blows the center column down to the lowest layer, terrain only: DESIGN.md#the-shaft-rule
    private void BlowShaft()
    {
        if (_blockObject.IsPreview)
        {
            return;
        }
        var toDig = ShaftScan.DigCells(_terrainService, _blockService, _blockObject, _blockCache);
        if (toDig.Count > 0)
        {
            _terrainService.UnsetTerrain(toDig);
            PlayBlow();
        }
    }

    // the dynamite boom at the wellhead, the sound on the model so it plays even if the prefab is missing
    private void PlayBlow()
    {
        if (_buildingModel.FinishedModel != null)
        {
            _explosionSound.Play(_buildingModel.FinishedModel);
        }
        var prefab = _assetLoader.LoadSafe<GameObject>(ExplosionPrefabPath);
        if (prefab != null)
        {
            UnityEngine.Object.Instantiate(prefab).transform.position = _blockObjectCenter.WorldCenter;
        }
    }

    // the well can reach the bottom unless a foreign block sits in the column: DESIGN.md#the-shaft-rule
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

    private (bool Occupied, bool ByTerrain) IsShaftCellOccupied(Vector3Int shaft, int z)
    {
        var cell = new Vector3Int(shaft.x, shaft.y, z);
        if (_terrainService.Underground(cell))
        {
            return (true, true);
        }
        return (ShaftScan.IsForeignBlock(_blockService, _blockObject, cell, _blockCache), false);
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
        if (change.x == ShaftCell.x && change.y == ShaftCell.y)
        {
            RefreshShaft(_blockObject.IsFinished);
        }
    }

    private void RefreshShaft(bool finished)
    {
        var scan = ScanShaft();
        _shaftStatus.Toggle(finished && !Reaches(scan));
        UpdateCasing(scan.Bottom, finished && !_blockObject.IsPreview);
    }

    // the casing tube spans from the drum bottom to the surface under the center: DESIGN.md#the-shaft-rule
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

    private Mesh NewWaterDisc()
    {
        var mesh = new Mesh();
        var vertices = new Vector3[WaterDiscSegments + 1];
        var normals = new Vector3[WaterDiscSegments + 1];
        var triangles = new int[WaterDiscSegments * 3];
        for (var i = 0; i < WaterDiscSegments; i++)
        {
            var angle = 2f * Mathf.PI * i / WaterDiscSegments;
            vertices[i] = new Vector3(Mathf.Cos(angle) * WaterDiscRadius, 0f, Mathf.Sin(angle) * WaterDiscRadius);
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

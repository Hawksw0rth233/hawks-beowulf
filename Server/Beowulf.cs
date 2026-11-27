using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using SPTarkov.DI.Annotations;
using SPTarkov.Server.Core.DI;
using SPTarkov.Server.Core.Helpers.Profile;
using SPTarkov.Server.Core.Models.Eft.Common.Tables;
using SPTarkov.Server.Core.Models.Spt.Tables;
using Path = System.IO.Path;

namespace Hawks.Beowulf;

[Injectable(TypePriority = OnLoadOrder.TraderRegistration - 1)]
public sealed class Beowulf(
    WTTServerCommonLib.WTTServerCommonLib commonLib,
    GlobalTable globals,
    TemplateTable templates,
    TradersTable traders,
    HandbookHelper handbook
) : IOnLoad
{
    public async Task OnLoadAsync(CancellationToken token)
    {
        var assembly = Assembly.GetExecutingAssembly();
        await commonLib.CustomItemServiceExtended.CreateCustomItems(assembly);
        string directory = Path.GetDirectoryName(assembly.Location)!;
        using var doc = JsonDocument.Parse(
            File.ReadAllText(Path.Combine(directory, "beowulf-preset.json"))
        );
        var preset = doc.RootElement;
        string id = preset.GetProperty("id").GetString()!;
        string weapon = preset.GetProperty("weapon").GetString()!;
        var items = new List<Item>();
        foreach (var entry in preset.GetProperty("items").EnumerateArray())
        {
            string template = entry.GetProperty("tpl").GetString()!;
            if (!templates.Items.ContainsKey(template))
                throw new InvalidDataException("Missing Beowulf preset template " + template);
            var item = new Item { Id = entry.GetProperty("id").GetString()!, Template = template };
            if (entry.TryGetProperty("parent", out var parent))
            {
                item.ParentId = parent.GetString()!;
                item.SlotId = entry.GetProperty("slot").GetString();
            }
            items.Add(item);
        }
        globals.ItemPresets[id] = new Preset
        {
            Id = id,
            Encyclopedia = weapon,
            Parent = items[0].Id,
            Type = "Preset",
            Name = preset.GetProperty("name").GetString()!,
            ChangeWeaponName = false,
            Items = items,
        };
        AddPeacekeeperOffer(items);
    }

    private void AddPeacekeeperOffer(List<Item> preset)
    {
        const string traderId = "5935c25fb3acc3127c3d8cd9";
        const string dollars = "5696686a4bdc2da3298b456a";
        var assort = traders.GetTrader(traderId)!.Assort;
        var offerIds = new Dictionary<string, string>();
        for (int index = 0; index < preset.Count; index++)
        {
            byte[] hash = SHA256.HashData(
                Encoding.UTF8.GetBytes($"team.aminus.beowulf/peacekeeper/{index}")
            );
            offerIds.Add(preset[index].Id.ToString(), Convert.ToHexStringLower(hash.AsSpan(0, 12)));
        }

        string offerId = offerIds[preset[0].Id.ToString()];
        if (assort.Items.Any(item => item.Id == offerId))
            return;

        foreach (var part in preset)
        {
            bool root = part.Id == preset[0].Id;
            assort.Items.Add(
                new Item
                {
                    Id = offerIds[part.Id.ToString()],
                    Template = part.Template,
                    ParentId = root ? "hideout" : offerIds[part.ParentId!.ToString()!],
                    SlotId = root ? "hideout" : part.SlotId,
                    Upd = root ? new() { UnlimitedCount = true, StackObjectsCount = 999999 } : null,
                }
            );
        }

        double price = handbook.FromRoubles(handbook.GetTemplatePriceForItems(preset), dollars);
        assort.BarterScheme[offerId] =
        [
            [new() { Template = dollars, Count = price }],
        ];
        assort.LoyalLevelItems[offerId] = 3;
    }
}

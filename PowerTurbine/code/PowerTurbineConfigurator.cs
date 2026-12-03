using Bindito.Core;
using Timberborn.TemplateInstantiation;

namespace PowerTurbine;

// design: DESIGN.md#one-way-flow
[Context("Game")]
public class PowerTurbineConfigurator : Configurator
{
    public override void Configure()
    {
        Bind<OneWayFlow>().AsTransient();
        MultiBind<TemplateModule>().ToProvider<TemplateModuleProvider>().AsSingleton();
    }

    private class TemplateModuleProvider : IProvider<TemplateModule>
    {
        public TemplateModule Get()
        {
            var builder = new TemplateModule.Builder();
            builder.AddDecorator<OneWayFlowSpec, OneWayFlow>();
            return builder.Build();
        }
    }
}

param([switch]$ValidateOnly,[switch]$ValidateLive,[ValidateSet('personal','university')][string]$ValidationAccount='personal',[switch]$ServerMonitor,[switch]$ValidateMonitor,[switch]$ValidateMonitorLive)
Add-Type -AssemblyName PresentationFramework,PresentationCore,WindowsBase,System.Windows.Forms,System.Drawing,System.Net.Http
$script:base=Split-Path -Parent $MyInvocation.MyCommand.Path
$script:account=if($ValidateOnly -or $ValidateLive){$ValidationAccount}else{'personal'}
$script:exiting=$false
$script:request=$null
$script:aiRequests=@{}
$script:accountActivity=@{}
$script:controlRequest=$null
$script:modelNodes=@{}
$script:modelKey=""
$script:controlVersion=0
$handler=New-Object System.Net.Http.HttpClientHandler
$handler.UseProxy=$false
$script:client=[System.Net.Http.HttpClient]::new($handler)
$script:client.Timeout=[TimeSpan]::FromSeconds(20)
$script:origin='http://127.0.0.1:8000'
if($ServerMonitor -or $ValidateMonitor -or $ValidateMonitorLive){
 $ServerMonitor=$true
 Import-Module (Join-Path $script:base 'ServerMonitor.psm1') -Force
 $config=Get-Content -LiteralPath (Join-Path $script:base 'monitor.json') -Raw|ConvertFrom-Json
 $script:origin=[string]$config.origin
 $script:portalOrigin=if($config.portal_origin){[string]$config.portal_origin}else{'http://adamserver'}
 $null=Get-MonitorCredentialTarget $script:origin
 $handler.AllowAutoRedirect=$false
 $script:client.Timeout=[TimeSpan]::FromSeconds(5)
 $script:monitorData=$null;$script:monitorFailed=$true
}
[xml]$xaml=@'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" Title="Postmark" Width="390" SizeToContent="Height" MinHeight="440" MaxHeight="740" ResizeMode="NoResize" WindowStartupLocation="CenterScreen" Background="#FAF9F6" FontFamily="Segoe UI" ShowInTaskbar="False">
 <Window.Resources>
  <Style TargetType="Button"><Setter Property="Padding" Value="12,8"/><Setter Property="Background" Value="#F5FFFFFF"/><Setter Property="BorderBrush" Value="#242321"/><Setter Property="BorderThickness" Value="1"/><Setter Property="Cursor" Value="Hand"/><Setter Property="FontSize" Value="12"/></Style>
  <Style TargetType="TextBlock"><Setter Property="Foreground" Value="#242321"/><Setter Property="TextWrapping" Value="Wrap"/></Style>
 </Window.Resources>
 <Grid Margin="20"><Grid.RowDefinitions><RowDefinition Height="Auto"/><RowDefinition Height="14"/><RowDefinition Height="Auto"/><RowDefinition Height="Auto"/></Grid.RowDefinitions>
  <StackPanel><Grid Margin="0,0,0,9"><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width="Auto"/></Grid.ColumnDefinitions><TextBlock Text="Postmark" FontSize="22" FontWeight="Bold"/><CheckBox Name="Pin" Grid.Column="1" Content="Pin" VerticalAlignment="Center" ToolTip="Keep this panel above other windows"/></Grid><ComboBox Name="Account" Height="30" SelectedIndex="0" AutomationProperties.Name="Email account"><ComboBoxItem Content="Personal Gmail"/><ComboBoxItem Content="University Gmail"/></ComboBox></StackPanel>
  <Border Grid.Row="2" Background="#EFFFFFFF" BorderBrush="#242321" BorderThickness="1" CornerRadius="10" Padding="14" Margin="0,0,0,12"><StackPanel>
   <StackPanel Name="ProgressSummary"><TextBlock Text="Organized" FontSize="12" Foreground="#6D695F"/>
   <Grid Margin="0,2,0,5"><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width="Auto"/></Grid.ColumnDefinitions><TextBlock Name="Organized" Text="—" FontSize="29" FontWeight="SemiBold"/><TextBlock Name="Percentage" Grid.Column="1" Text="—" FontSize="18" VerticalAlignment="Center"/></Grid>
   <ProgressBar Name="OrganizationProgress" Height="6" Minimum="0" Maximum="100" Foreground="#52775F" Background="#E7E5DF" BorderThickness="0"/>
   <TextBlock Name="ProgressCounts" FontSize="10" Foreground="#777167" Margin="0,4,0,12"/>
   <Grid><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition/></Grid.ColumnDefinitions><StackPanel><TextBlock Text="Waiting for AI" FontSize="11" Foreground="#6D695F"/><TextBlock Name="Awaiting" Text="—" FontSize="22" FontWeight="SemiBold"/></StackPanel><StackPanel Grid.Column="1"><TextBlock Text="Remaining in Other" FontSize="11" Foreground="#6D695F"/><TextBlock Name="RemainingOther" Text="—" FontSize="22" FontWeight="SemiBold"/></StackPanel></Grid>
   </StackPanel><Border BorderBrush="#DDD9D0" BorderThickness="0,1,0,0" Margin="0,10,0,0" Padding="0,9,0,0"><StackPanel><TextBlock Text="AI activity · All accounts" FontSize="10" Foreground="#777167" Margin="0,0,0,4"/><TextBlock Name="AIStatus" Text="Checking status…" FontSize="13" FontWeight="SemiBold"/><TextBlock Name="AIHint" FontSize="10" Foreground="#777167" TextTrimming="CharacterEllipsis" TextWrapping="NoWrap" Margin="0,3,0,0"/><ScrollViewer Name="ModelsScroll" VerticalScrollBarVisibility="Auto" HorizontalScrollBarVisibility="Disabled" MaxHeight="230" Margin="0,5,0,0"><StackPanel Name="ActiveModels"/></ScrollViewer><TextBlock Name="LastAI" FontSize="10" Foreground="#777167" Margin="0,4,0,0"/></StackPanel></Border>
  </StackPanel></Border>
  <StackPanel Grid.Row="3"><Grid Margin="0,0,0,9"><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width="10"/><ColumnDefinition/></Grid.ColumnDefinitions><Button Name="ToggleAI" Content="Pause AI" IsEnabled="False" ToolTip="Stop new AI work for the selected account; current work finishes safely"/><Button Name="ToggleLocal" Grid.Column="2" Content="Pause local" IsEnabled="False" ToolTip="Pause Ollama for both accounts. Cloud work continues; current local work finishes safely."/></Grid><Grid><Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width="Auto"/><ColumnDefinition Width="8"/><ColumnDefinition Width="Auto"/></Grid.ColumnDefinitions><Button Name="OpenApp" Content="Open app" HorizontalAlignment="Left" Background="#242321" Foreground="White"/><Button Name="Refresh" Content="Refresh" Grid.Column="1"/><Button Name="HidePanel" Content="Hide" Grid.Column="3" ToolTip="Keep running in the system tray"/></Grid><TextBlock Name="Notice" FontSize="10" Foreground="#777167" Margin="0,4,0,0"/></StackPanel>
 </Grid>
</Window>
'@
$reader=New-Object System.Xml.XmlNodeReader($xaml)
$window=[Windows.Markup.XamlReader]::Load($reader)
$nodes=@{}
foreach($name in @('Account','Organized','Percentage','OrganizationProgress','ProgressCounts','Awaiting','RemainingOther','AIStatus','AIHint','LastAI','ActiveModels','ModelsScroll','ToggleAI','ToggleLocal','Pin','HidePanel','OpenApp','Refresh','Notice','ProgressSummary')){$nodes[$name]=$window.FindName($name)}
$window.MaxHeight=[Math]::Min(740,[Windows.SystemParameters]::WorkArea.Height-30)
$nodes.Account.SelectedIndex=if($script:account -eq 'university'){1}else{0}
$iconPath=Join-Path $script:base 'email-agent.ico'
if(Test-Path $iconPath){$window.Icon=[System.Windows.Media.Imaging.BitmapFrame]::Create([Uri]$iconPath)}
function Open-Postmark([string]$path){
 if($ServerMonitor){Start-Process ($script:portalOrigin+'/apps/email-agent'+$path+'?account='+$script:account)}else{Start-Process ($script:origin+$path+'?account='+$script:account)}
}
function Render-Monitor {
 $view=Get-MonitorView $script:monitorData $script:monitorFailed
 $script:accountActivity.Clear()
 foreach($scope in @('personal','university')){
  $runs=@($view.active|Where-Object {$_.account -eq $scope}|ForEach-Object {[pscustomobject]@{id=0;account=$_.account;provider=$_.provider;model=$_.model;started_at=$_.started_at;lease_until=$_.lease_until;task='Model request'}})
  Render-AI ([pscustomobject]@{active=$runs;state='Idle';queued=0;refreshed_at=([DateTimeOffset]::UtcNow.ToUnixTimeSeconds())}) $scope
 }
 $nodes.AIStatus.Text='● '+(Get-Culture).TextInfo.ToTitleCase($view.state)
 $nodes.AIStatus.Foreground=if($view.state -eq 'running'){'#52775F'}elseif($view.state -eq 'unreachable'){'#AA8750'}else{'#85817A'}
 $nodes.AIHint.Text='Read-only server monitor'
 $nodes.LastAI.Text=if($script:lastRefresh){'Last successful refresh: '+$script:lastRefresh.ToString('dd MMM HH:mm:ss')}else{'No successful status refresh yet'}
 $nodes.Notice.Text=if($view.state -eq 'unreachable'){'Status unavailable; retrying. Old model activity is hidden.'}else{''}
 if($tray){$tray.Text='Postmark · '+$view.state}
}
function Poll-Monitor {
 if($script:request -and $script:request.IsCompleted){
  $response=$null
  try {
   $response=$script:request.GetAwaiter().GetResult();$response.EnsureSuccessStatusCode()|Out-Null
   $script:monitorData=$response.Content.ReadAsStringAsync().GetAwaiter().GetResult()|ConvertFrom-Json
   $script:monitorFailed=(Get-MonitorView $script:monitorData).state -eq 'unreachable'
   if(-not $script:monitorFailed){$script:lastRefresh=[DateTimeOffset]::Now}
  }catch{$script:monitorFailed=$true}finally{if($response){$response.Dispose()};if($script:monitorMessage){$script:monitorMessage.Dispose();$script:monitorMessage=$null};$script:request=$null}
 }
 Render-Monitor
 if(-not $script:request -and ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()-[long]$script:monitorTick) -ge 5){$script:monitorTick=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds();Refresh-Status}
}
function Refresh-Status {
 if($ServerMonitor){
  if($script:request){return}
  $script:monitorTick=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
  try {
   $message=[System.Net.Http.HttpRequestMessage]::new([System.Net.Http.HttpMethod]::Get,$script:origin+'/monitor/status')
   $message.Headers.Authorization=[System.Net.Http.Headers.AuthenticationHeaderValue]::new('Bearer',(Get-MonitorCredential $script:origin))
   $script:monitorMessage=$message;$script:request=$script:client.SendAsync($message)
  }catch{$script:monitorFailed=$true;Render-Monitor}
  return
 }
 if($script:request -and -not $script:request.IsCompleted){return}
 $script:requestAccount=$script:account
 $script:requestVersion=$script:controlVersion
 $script:request=$script:client.GetAsync($script:origin+'/api/control/'+$script:account)

}
function Render-Control($data){
 $script:lastRefresh=[DateTimeOffset]::Now
 $p=$data.progress
 $nodes.Organized.Text=('{0:N0}' -f [long]$p.organized)
 $percent=if($p.total -gt 0){100.0*$p.organized/$p.total}else{0}
 $nodes.Percentage.Text=('{0:N1}%' -f $percent)
 $nodes.OrganizationProgress.Value=$percent
 $nodes.ProgressCounts.Text=('{0:N0} discovered or indexed messages' -f [long]$p.total)
 $nodes.Awaiting.Text=('{0:N0}' -f [long]$p.waiting_ai)
 $nodes.RemainingOther.Text=if($null -ne $p.remaining_other){'{0:N0}' -f [long]$p.remaining_other}else{'—'}
 $script:lastProgress=$p
 $script:organizationEnabled=$data.engine.local_policy.enabled
 $script:localEnabled=$data.engine.local_enabled
 $nodes.ToggleAI.Content=if($script:organizationEnabled -eq $false){'Resume AI'}else{'Pause AI'}
 $nodes.ToggleLocal.Content=if($script:localEnabled -eq $false){'Resume local'}else{'Pause local'}
 $nodes.ToggleAI.IsEnabled=($null -ne $script:organizationEnabled -and -not $script:controlRequest)
 $nodes.ToggleLocal.IsEnabled=($null -ne $script:localEnabled -and -not $script:controlRequest)
 if($script:currentActivity -and $script:currentActivity.refreshed_at -gt $data.activity.refreshed_at){Render-AI $script:currentActivity}else{Render-AI $data.activity}
 $nodes.Refresh.ToolTip='Last status refresh: '+$script:lastRefresh.ToString('HH:mm:ss')
 $nodes.Notice.Text=if($data.stale){'Showing saved progress; retrying.'}else{''}
 if($data.latest_verified_classification){$time=[DateTimeOffset]::Parse($data.latest_verified_classification.updated_at.Replace(' ','T')+'Z').ToLocalTime();$nodes.LastAI.Text='Last verified category: '+$time.ToString('dd MMM HH:mm')}else{$nodes.LastAI.Text='No verified classification recorded.'}
}
function Render-AI($activity,[string]$activityAccount=$script:account){
 $now=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
 if($activity -and $activityAccount -in @('personal','university')){
  $saved=$script:accountActivity[$activityAccount]
  if(-not $saved -or [double]$activity.refreshed_at -ge [double]$saved.refreshed_at){$script:accountActivity[$activityAccount]=$activity}
 }
 $script:currentActivity=$script:accountActivity[$script:account]
 # Activity is application-wide; counts and controls remain account-specific.
 $active=@(foreach($scope in @('personal','university')){
  $script:accountActivity[$scope].active | Where-Object {$_.account -eq $scope -and $_.lease_until -gt $now}
 })
 $key=(@($active | ForEach-Object {[string]$_.account+'|'+$_.id+'|'+$_.provider+'|'+$_.model+'|'+$_.task+'|'+$_.started_at}) -join ';')
 if($key -ne $script:modelKey){
  $nodes.ActiveModels.Children.Clear();$script:modelNodes=@{};$script:modelKey=$key
  foreach($r in $active){
   $row=New-Object Windows.Controls.Border;$row.Background='#EDF3ED';$row.CornerRadius=[Windows.CornerRadius]::new(6);$row.Padding=[Windows.Thickness]::new(8);$row.Margin=[Windows.Thickness]::new(0,0,0,5)
   $stack=New-Object Windows.Controls.StackPanel
   $title=New-Object Windows.Controls.TextBlock;$title.Text=([string]$r.provider+' · '+[string]$r.model);$title.FontSize=11;$title.FontWeight='SemiBold';$title.ToolTip=$title.Text
   $detail=New-Object Windows.Controls.TextBlock;$detail.FontSize=10;$detail.Foreground='#667461';$detail.Margin=[Windows.Thickness]::new(0,3,0,0)
   $stack.Children.Add($title)|Out-Null;$stack.Children.Add($detail)|Out-Null;$row.Child=$stack;$nodes.ActiveModels.Children.Add($row)|Out-Null
   $id=[string]$r.account+'|'+$r.id+'|'+$r.provider+'|'+$r.model+'|'+$r.started_at;$script:modelNodes[$id]=$detail
  }
 }
 foreach($r in $active){
  $elapsed=[TimeSpan]::FromSeconds([Math]::Max(0,$now-$r.started_at));$duration=if($elapsed.TotalHours -ge 1){'{0:00}:{1:00}:{2:00}' -f [int][Math]::Floor($elapsed.TotalHours),$elapsed.Minutes,$elapsed.Seconds}else{'{0:00}:{1:00}' -f [int][Math]::Floor($elapsed.TotalMinutes),$elapsed.Seconds}
  $id=[string]$r.account+'|'+$r.id+'|'+$r.provider+'|'+$r.model+'|'+$r.started_at;$accountName=if($r.account -eq 'university'){'University'}else{'Personal'};$script:modelNodes[$id].Text=($accountName+' · '+[string]$r.task+' · '+$duration)
 }
 $nodes.ModelsScroll.Visibility=if($active.Count){'Visible'}else{'Collapsed'}
 if($active.Count -gt 0){
  $nodes.AIStatus.Text='● Processing · '+$active.Count+' model'+$(if($active.Count -ne 1){'s'}else{''});$nodes.AIStatus.Foreground='#52775F'
  $selectedActive=@($active|Where-Object {$_.account -eq $script:account})
  $nodes.AIHint.Text=if($script:organizationEnabled -eq $false -and $selectedActive.Count){'Selected account paused · finishing current tasks'}elseif($script:organizationEnabled -eq $false){'Selected account paused · other account working'}elseif($script:localEnabled -eq $false -and @($active|Where-Object {$_.provider -eq 'ollama'}).Count){'Local paused · current task finishes safely'}else{''}
  $nodes.AIHint.ToolTip=$null
 }else{
  $selectedActivity=$script:accountActivity[$script:account]
  $state=[string]$selectedActivity.state
  if($state -eq 'Processing'){$state=if($selectedActivity.queued -gt 0){'Waiting for provider'}else{'Idle'}}
  if($state -notin @('Queued','Waiting for provider','Waiting for eligible model','No qualified model','Needs stronger evidence','Awaiting account permission','Waiting for budget','Waiting for email content','Rate limited','Memory constrained','Paused','Idle')){$state='Waiting for provider'}
  $nodes.AIStatus.Text='● '+$state
  $nodes.AIStatus.Foreground=if($state -in @('Queued','Waiting for provider','Waiting for eligible model','No qualified model','Needs stronger evidence','Awaiting account permission','Waiting for budget','Waiting for email content','Rate limited','Memory constrained')){'#AA8750'}else{'#85817A'}
  $nodes.AIHint.Text='';$nodes.AIHint.ToolTip=$null
 }
}
function Poll-Status {
 if($ServerMonitor){Poll-Monitor;return}
 if($script:controlRequest -and $script:controlRequest.IsCompleted){
  $response=$null
  try{$response=$script:controlRequest.GetAwaiter().GetResult();$response.EnsureSuccessStatusCode()|Out-Null;$nodes.Notice.Text='Saved. Current work finishes safely.'}
  catch{$nodes.Notice.Text='Control not confirmed; refreshing status.'}
  finally{if($response){$response.Dispose()};$script:controlRequest=$null;$script:controlMessage.Dispose();$nodes.Account.IsEnabled=$true;$script:organizationEnabled=$null;$script:localEnabled=$null;$script:controlVersion++;Refresh-Status}
 }
 foreach($scope in @('personal','university')){
  $pending=$script:aiRequests[$scope]
  if($pending -and $pending.IsCompleted){
   $response=$null
   try{$response=$pending.GetAwaiter().GetResult();$response.EnsureSuccessStatusCode()|Out-Null;$activity=$response.Content.ReadAsStringAsync().GetAwaiter().GetResult()|ConvertFrom-Json;Render-AI $activity $scope}catch{}finally{if($response){$response.Dispose()};$script:aiRequests.Remove($scope)}
  }
 }
 if($window.IsVisible -and ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()-[long]$script:activityTick) -ge 5){
  $script:activityTick=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
  foreach($scope in @('personal','university')){if(-not $script:aiRequests[$scope]){$script:aiRequests[$scope]=$script:client.GetAsync($script:origin+'/api/control/'+$scope+'?activity_only=true')}}
 }
 if($window.IsVisible -and $script:accountActivity.Count -gt 0 -and $script:elapsedTick -ne [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()){$script:elapsedTick=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds();Render-AI $script:accountActivity[$script:account]}
 if($script:request -and $script:request.IsCompleted){
  $response=$null
  try{$response=$script:request.GetAwaiter().GetResult();$response.EnsureSuccessStatusCode()|Out-Null;$data=$response.Content.ReadAsStringAsync().GetAwaiter().GetResult()|ConvertFrom-Json;if($script:requestAccount -eq $script:account -and $script:requestVersion -eq $script:controlVersion){Render-Control $data}}
  catch{$nodes.Notice.Text='Refresh delayed; showing saved status.'}
  finally{if($response){$response.Dispose()};$script:request=$null;if($script:requestAccount -ne $script:account -or $script:requestVersion -ne $script:controlVersion){Refresh-Status}}
 }
}
$nodes.Account.Add_SelectionChanged({
$script:organizationEnabled=$null;$script:localEnabled=$null;$nodes.ToggleAI.IsEnabled=$false;$nodes.ToggleLocal.IsEnabled=$false;$nodes.ActiveModels.Children.Clear();$script:modelNodes=@{};$script:modelKey='';$script:currentActivity=$null;$script:lastProgress=$null;$nodes.OrganizationProgress.Value=0
 $script:account=if($nodes.Account.SelectedIndex -eq 1){'university'}else{'personal'}
 foreach($name in @('Organized','Percentage','Awaiting','RemainingOther','LastAI','ProgressCounts')){$nodes[$name].Text='—'}
 $nodes.AIStatus.Text='Checking status…';$nodes.AIStatus.Foreground='#85817A';$nodes.AIHint.Text='';$nodes.Notice.Text='';Render-AI $script:accountActivity[$script:account];Refresh-Status
})
$nodes.OpenApp.Add_Click({Open-Postmark '/groups'})
$nodes.Refresh.Add_Click({Refresh-Status})
$nodes.HidePanel.Add_Click({$window.Hide()})
$nodes.Pin.Add_Checked({$window.Topmost=$true})
$nodes.Pin.Add_Unchecked({$window.Topmost=$false})
function Build-Control([string]$kind,[bool]$enabled){
 $path=if($kind -eq 'local'){'/api/hybrid/'+$script:account+'/providers/ollama'}else{'/api/organizer/'+$script:account+'/local-policy'}
 $payload=if($kind -eq 'local'){@{enabled=$enabled}}else{@{enabled=$enabled;approved=$enabled}}
 $message=[System.Net.Http.HttpRequestMessage]::new([System.Net.Http.HttpMethod]::Post,$script:origin+$path)
 $message.Headers.Add('X-Email-Agent-Action','message-management');$message.Headers.Add('Origin',$script:origin)
 $message.Content=[System.Net.Http.StringContent]::new(($payload|ConvertTo-Json -Compress),[Text.Encoding]::UTF8,'application/json')
 return $message
}
function Start-Control([string]$kind){
 if($ServerMonitor){throw 'Server monitor is read-only'}
 if($script:controlRequest){return}
 $current=if($kind -eq 'local'){$script:localEnabled}else{$script:organizationEnabled}
 if($null -eq $current){return}
 $script:controlMessage=Build-Control $kind (-not [bool]$current)
 $nodes.ToggleAI.IsEnabled=$false;$nodes.ToggleLocal.IsEnabled=$false;$nodes.Account.IsEnabled=$false;$nodes.Notice.Text='Saving…'
 $script:controlRequest=$script:client.SendAsync($script:controlMessage)
}
$nodes.ToggleAI.Add_Click({Start-Control 'account'})
$nodes.ToggleLocal.Add_Click({Start-Control 'local'})
if($ServerMonitor){
 $nodes.ProgressSummary.Visibility='Collapsed';$nodes.Account.Visibility='Collapsed'
 $nodes.ToggleAI.Visibility='Collapsed';$nodes.ToggleLocal.Visibility='Collapsed'
 $window.MinHeight=260;$window.Title='Postmark · Server monitor'
}
if($ValidateMonitor -or $ValidateMonitorLive){
 $ErrorActionPreference='Stop'
 $now=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
 $script:monitorData=[pscustomobject]@{observed_at=$now;state='running';active=@([pscustomobject]@{account='personal';provider='fixture';model='synthetic';started_at=$now-2;lease_until=$now+60})};$script:monitorFailed=$false
 Render-Monitor
 if($nodes.AIStatus.Text -ne '● Running' -or $nodes.ActiveModels.Children.Count -ne 1){throw 'Current model missing'}
 $script:lastRefresh=[DateTimeOffset]::Now;$saved=$nodes.LastAI.Text
 $script:monitorFailed=$true;Render-Monitor
 if($nodes.AIStatus.Text -ne '● Unreachable' -or $nodes.ActiveModels.Children.Count){throw 'Old model represented as live during outage'}
 $script:monitorData.state='idle';$script:monitorData.active=@();$script:monitorFailed=$false;Render-Monitor
 if($nodes.AIStatus.Text -ne '● Idle'){throw 'Recovery state wrong'}
 if($ValidateMonitorLive){
  Refresh-Status;$null=$script:request.GetAwaiter().GetResult();Poll-Monitor
  if($script:monitorFailed -or -not $script:lastRefresh){throw 'Actual server status failed'}
  Write-Output ('PASS live server state: '+$nodes.AIStatus.Text)
  $successful=$script:lastRefresh
  $healthyClient=$script:client
  $offlineHandler=[System.Net.Http.HttpClientHandler]::new();$offlineHandler.UseProxy=$true;$offlineHandler.Proxy=[System.Net.WebProxy]::new('http://127.0.0.1:9');$offlineHandler.AllowAutoRedirect=$false
  $script:client=[System.Net.Http.HttpClient]::new($offlineHandler);$script:client.Timeout=[TimeSpan]::FromSeconds(3)
  try {
   Refresh-Status;try{$null=$script:request.GetAwaiter().GetResult()}catch{};Poll-Monitor
   if($nodes.AIStatus.Text -ne '● Unreachable' -or $nodes.ActiveModels.Children.Count -or $script:lastRefresh -ne $successful){throw 'Network outage showed stale live status'}
  }finally{$script:client.Dispose();$script:client=$healthyClient}
  Refresh-Status;$null=$script:request.GetAwaiter().GetResult();Poll-Monitor
  if($script:monitorFailed -or $script:lastRefresh -le $successful){throw 'Actual server recovery failed'}
  Write-Output 'PASS actual Windows HTTP failure in isolated monitor client and recovery to real server; network adapters unchanged.'
 }
 $script:client.Dispose();$window.Close()
 Write-Output 'PASS existing WPF Tray: read-only server mode, current models, outage hides stale activity, recovery and last refresh.'
 exit
}
if($ValidateOnly -or $ValidateLive){
 $ErrorActionPreference='Stop'
 $fixture=[pscustomobject]@{progress=[pscustomobject]@{total=100;organized=40;waiting_ai=23;remaining_other=17};activity=[pscustomobject]@{active=@();state='Rate limited';queued=23};engine=[pscustomobject]@{local_policy=[pscustomobject]@{enabled=$true};local_enabled=$true};new_mail=999;awaiting_analysis=888;latest_verified_classification=$null;stale=$false}
 Render-Control $fixture
 if($nodes.Organized.Text -ne '40' -or $nodes.Percentage.Text -ne '40.0%' -or $nodes.Awaiting.Text -ne '23' -or $nodes.RemainingOther.Text -ne '17'){throw 'Panel mixed unrelated message populations'}
 if($nodes.AIStatus.Text -ne '● Rate limited'){throw 'Rate limit lost'}
 foreach($state in @('Paused','Idle','Memory constrained','Waiting for provider')){$fixture.activity.state=$state;Render-AI $fixture.activity;if($nodes.AIStatus.Text -ne ('● '+$state)){throw 'Incorrect waiting state'}}
 $now=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
 $fixture.activity.active=@([pscustomobject]@{account=$script:account;provider='synthetic';model='fixture';started_at=$now-12;lease_until=$now+60});Render-AI $fixture.activity
 if($nodes.AIStatus.Text -ne '● Processing · 1 model' -or @($script:modelNodes.Values)[0].Text -notlike '*00:12'){throw 'Active inference timing lost'}
 $fixture.activity.active[0].lease_until=$now-1;Render-AI $fixture.activity
 if($nodes.AIStatus.Text -like '● Processing*'){throw 'Expired lease remained active'}
 $fixture.activity.active[0].lease_until=$now+60;$fixture.activity.active[0].account='different-account';Render-AI $fixture.activity
 if($nodes.AIStatus.Text -like '● Processing*'){throw 'Other account leaked into active status'}
 $otherAccount=if($script:account -eq 'personal'){'university'}else{'personal'}
 $otherActivity=[pscustomobject]@{active=@([pscustomobject]@{id=42;account=$otherAccount;provider='zai';model='glm-4.5-flash';task='Analyzing mail and tags';started_at=$now-8;lease_until=$now+60});state='Processing';queued=1}
 Render-AI $otherActivity $otherAccount
 if($nodes.ActiveModels.Children.Count -ne 1 -or $nodes.AIStatus.Text -ne '● Processing · 1 model'){throw 'Activity in the other mailbox was hidden'}
 $accountLabel=if($otherAccount -eq 'university'){'University'}else{'Personal'}
 if(@($script:modelNodes.Values)[0].Text -notlike ($accountLabel+' · *')){throw 'Active model lost its mailbox label'}
 $selectedEmpty=[pscustomobject]@{active=@();state='Queued';queued=23}
 Render-AI $selectedEmpty $script:account
 if($nodes.ActiveModels.Children.Count -ne 1){throw 'Selected-account refresh erased other mailbox activity'}
 if($nodes.Organized.Text -ne '40' -or $nodes.Awaiting.Text -ne '23'){throw 'Cross-mailbox activity changed selected-account counts'}
 $originalAccount=$script:account;$script:account=$otherAccount;Render-AI $otherActivity $otherAccount
 if($nodes.ActiveModels.Children.Count -ne 1){throw 'Switching the selected mailbox hid current model activity'}
 $script:account=$originalAccount;$script:accountActivity.Clear()
 foreach($scope in @('personal','university')){
  $sample=if($scope -eq $otherAccount){$otherActivity}else{$selectedEmpty}
  $reply=[System.Net.Http.HttpResponseMessage]::new([System.Net.HttpStatusCode]::OK)
  $reply.Content=[System.Net.Http.StringContent]::new(($sample|ConvertTo-Json -Depth 8))
  $script:aiRequests[$scope]=[System.Threading.Tasks.Task]::FromResult($reply)
 }
 Poll-Status
 if($nodes.ActiveModels.Children.Count -ne 1 -or $nodes.AIStatus.Text -ne '● Processing · 1 model'){throw 'Polling completion hid other-mailbox activity'}
 $script:accountActivity.Clear()

 $fixture.activity.active=@([pscustomobject]@{id=1;account=$script:account;provider='ollama';model='qwen3.5:4b';task='Classifying';started_at=$now-12;lease_until=$now+60},[pscustomobject]@{id=2;account=$script:account;provider='mistral';model='ministral-8b-latest';task='Classifying';started_at=$now-2;lease_until=$now+60},[pscustomobject]@{id=3;account=$script:account;provider='zai';model='glm-4.5-flash';task='Updating metadata';started_at=$now-1;lease_until=$now+60})
 Render-AI $fixture.activity
 if($nodes.ActiveModels.Children.Count -ne 3){throw 'Concurrent models were hidden'}
 $row=$nodes.ActiveModels.Children[0];Render-AI $fixture.activity;if(-not [object]::ReferenceEquals($row,$nodes.ActiveModels.Children[0])){throw 'Unchanged model rows rebuilt every tick'}
 foreach($kind in @('account','local')){$message=Build-Control $kind $false;try{$payload=$message.Content.ReadAsStringAsync().GetAwaiter().GetResult()|ConvertFrom-Json;if($payload.enabled -ne $false -or -not $message.Headers.Contains('X-Email-Agent-Action')){throw 'Unsafe control request'}}finally{$message.Dispose()}}
 if($ValidateLive){
  $data=$script:client.GetStringAsync($script:origin+'/api/control/'+$script:account).GetAwaiter().GetResult()|ConvertFrom-Json
  Render-Control $data
  $verifiedCounts=$nodes.ProgressCounts.Text
  $otherData=$script:client.GetStringAsync($script:origin+'/api/control/'+$otherAccount+'?activity_only=true').GetAwaiter().GetResult()|ConvertFrom-Json
  Render-AI $otherData $otherAccount
  if($nodes.ProgressCounts.Text -ne $verifiedCounts){throw 'Other-mailbox live activity changed selected counts'}
  $failed=[System.Threading.Tasks.TaskCompletionSource[System.Net.Http.HttpResponseMessage]]::new()
  $failed.SetException([System.Net.Http.HttpRequestException]::new('Synthetic local refresh failure'))
  $script:requestAccount=$script:account;$script:requestVersion=$script:controlVersion;$script:request=$failed.Task
  Poll-Status
  if($nodes.ProgressCounts.Text -ne $verifiedCounts){throw 'Transient failure discarded verified progress'}
  Refresh-Status;$script:request.GetAwaiter().GetResult()|Out-Null;Poll-Status
  if($nodes.Notice.Text -eq 'Refresh delayed; showing saved status.'){throw 'Refresh warning did not recover'}

 }
 $window.ShowActivated=$false;$window.Left=-10000;$window.Top=-10000
 $window.Show();$window.UpdateLayout();$window.Dispatcher.Invoke([Action]{},[Windows.Threading.DispatcherPriority]::Render);$root=$window.Content
 if($nodes.LastAI.TranslatePoint([Windows.Point]::new(0,$nodes.LastAI.ActualHeight),$root).Y -ge $nodes.OpenApp.TranslatePoint([Windows.Point]::new(0,0),$root).Y){throw 'Classification timestamp overlaps controls'}
 $visual=New-Object Windows.Media.DrawingVisual
 $context=$visual.RenderOpen()
 $width=[int][Math]::Ceiling($window.ActualWidth);$height=[int][Math]::Ceiling($window.ActualHeight)
 $context.DrawRectangle($window.Background,$null,[Windows.Rect]::new(0,0,$width,$height))
 $brush=New-Object Windows.Media.VisualBrush($root)
 $context.DrawRectangle($brush,$null,[Windows.Rect]::new(20,20,$root.ActualWidth,$root.ActualHeight))
 $context.Close()
 $image=New-Object Windows.Media.Imaging.RenderTargetBitmap($width,$height,96,96,[Windows.Media.PixelFormats]::Pbgra32)
 $image.Render($visual);$encoder=New-Object Windows.Media.Imaging.PngBitmapEncoder;$encoder.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($image))
 $file=[IO.File]::Create((Join-Path $script:base 'mini-preview.png'));try{$encoder.Save($file)}finally{$file.Dispose()}
 if($ValidateLive){Write-Output 'PASS native WPF rendered compactly with concurrent models and native controls; same-window transient failure retained progress and real GET recovered; no AI/Gmail calls.'}else{Write-Output 'PASS native WPF XAML loaded and rendered compactly with concurrent models and native controls; no HTTP/AI/Gmail calls.'}
 $window.Close();$script:client.Dispose();exit
}
$created=$false
$script:mutex=[Threading.Mutex]::new($true,'Local\PostmarkControlCenter',[ref]$created)
if(-not $created){$script:mutex.Dispose();$script:client.Dispose();exit}
$tray=New-Object System.Windows.Forms.NotifyIcon
$tray.Icon=if(Test-Path $iconPath){New-Object System.Drawing.Icon($iconPath)}else{[System.Drawing.SystemIcons]::Application}
$tray.Text='Postmark';$tray.Visible=$true
$menu=New-Object System.Windows.Forms.ContextMenuStrip
$show=$menu.Items.Add('Open Postmark panel');$activity=$menu.Items.Add('AI activity and usage');$activity.Add_Click({Open-Postmark '/ai-activity'});$exit=$menu.Items.Add('Exit panel');$tray.ContextMenuStrip=$menu
$show.Add_Click({$window.Show();$window.Activate();Refresh-Status})
$tray.Add_MouseClick({if($_.Button -eq [System.Windows.Forms.MouseButtons]::Left){$window.Show();$window.Activate();Refresh-Status}})
$exit.Add_Click({$script:exiting=$true;$window.Close();$app.Shutdown()})
$window.Add_Closing({if(-not $script:exiting){$_.Cancel=$true;$window.Hide()}})
$poll=New-Object Windows.Threading.DispatcherTimer;$poll.Interval=[TimeSpan]::FromSeconds(1);$poll.Add_Tick({Poll-Status});$poll.Start()
$timer=New-Object Windows.Threading.DispatcherTimer;$timer.Interval=[TimeSpan]::FromSeconds(10);$timer.Add_Tick({if($window.IsVisible){Refresh-Status}});$timer.Start()
$app=New-Object Windows.Application;$app.ShutdownMode=[Windows.ShutdownMode]::OnExplicitShutdown
Refresh-Status
try{$null=$app.Run($window)}finally{$poll.Stop();$timer.Stop();$tray.Visible=$false;$tray.Dispose();$script:mutex.ReleaseMutex();$script:mutex.Dispose();$script:client.Dispose()}
